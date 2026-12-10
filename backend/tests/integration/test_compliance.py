"""Compliance layer over HTTP: ownership data, blocked cross-entity transfers, and the accuracy evidence.

Facility D is Lakeside Mission Hospital (FAC-04): independently owned, holding Ceftriaxone that
Harbourview (FAC-01, "A") could physically use. The compliance layer must keep it out of every transfer path.
"""

import pytest

from app.engine.compliance import REASON_BLOCKED
from tests.integration.helpers import ADMIN, COORDINATOR, NORTHFIELD_IM, PROCUREMENT


def _entities(api) -> dict[str, dict]:
    return {e["name"]: e for e in api.get("/legal-entities").json()}


def test_legal_entities_group_facilities_by_owner(seeded, as_user, ids):
    entities = _entities(as_user(COORDINATOR))
    county = entities["County Health Network (Simulated)"]
    lakeside = entities["Lakeside Mission Hospital Trust (Simulated)"]
    assert county["entity_type"] == "GOVT_NETWORK" and lakeside["entity_type"] == "INDEPENDENT"
    assert {f["code"] for f in lakeside["facilities"]} == {"FAC-04"}
    # A, B and C (the scenario) share an owner, so routine rebalancing between them keeps working.
    assert {"FAC-01", "FAC-02", "FAC-03"} <= {f["code"] for f in county["facilities"]}
    assert len(county["facilities"]) == 9
    # Placeholders only: nothing resembles a real registration number.
    assert county["gstin"].startswith("SIM-") and lakeside["gstin"].startswith("SIM-")


def test_facility_entity_endpoint_explains_the_transfer_rule(seeded, as_user, ids):
    api = as_user(COORDINATOR)
    body = api.get(f"/facilities/{ids['facility']['FAC-04']}/entity").json()
    assert body["entity"]["name"].startswith("Lakeside Mission Hospital Trust")
    assert body["drug_licence_no"] == "SIM-DL-04" and body["district"]
    assert "patient-specific" in body["transfer_rule"]
    assert api.get("/facilities/999999/entity").status_code == 404


def test_facilities_expose_their_owner(seeded, as_user):
    facilities = {f["code"]: f for f in as_user(COORDINATOR).get("/facilities").json()}
    assert facilities["FAC-01"]["legal_entity_name"] == facilities["FAC-02"]["legal_entity_name"]
    assert facilities["FAC-04"]["legal_entity_name"] != facilities["FAC-01"]["legal_entity_name"]
    assert all(f["legal_entity_id"] is not None and f["drug_licence_no"] for f in facilities.values())


def test_routine_transfer_from_another_legal_entity_is_refused(fresh, as_user, ids):
    """A tries to borrow Ceftriaxone from D: refused, however much stock D holds."""
    coordinator = as_user(COORDINATOR)
    response = coordinator.post(
        "/transfers",
        {
            "source_facility_id": ids["facility"]["FAC-04"],
            "destination_facility_id": ids["facility"]["FAC-01"],
            "medicine_id": ids["medicine"]["MED-003"],
            "quantity": 20,
        },
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "BUSINESS_RULE_VIOLATION"
    failed = {check["code"]: check for check in error["details"]["failed_checks"]}
    assert set(failed) == {"TRANSFER_LEGALITY"}, "only the ownership rule fails; nothing else was even evaluated"
    assert REASON_BLOCKED in error["details"]["reasons"]
    assert "Lakeside Mission Hospital Trust" in failed["TRANSFER_LEGALITY"]["detail"]


def test_administrators_cannot_override_the_legality_rule(fresh, as_user, ids):
    admin = as_user(ADMIN)
    response = admin.post(
        "/transfers",
        {
            "source_facility_id": ids["facility"]["FAC-04"],
            "destination_facility_id": ids["facility"]["FAC-01"],
            "medicine_id": ids["medicine"]["MED-003"],
            "quantity": 5,
        },
    )
    assert response.status_code == 422


def test_engine_never_recommends_a_cross_entity_donor_and_explains_why(fresh, as_user, ids):
    procurement, coordinator = as_user(PROCUREMENT), as_user(COORDINATOR)
    procurement.post("/pipeline/run")
    recs = coordinator.get("/recommendations", type="TRANSFER", limit=200).json()["items"]
    assert recs
    fac_d = ids["facility"]["FAC-04"]
    assert all(r["source_facility"]["id"] != fac_d and r["facility"]["id"] != fac_d for r in recs)

    rec = next(r for r in recs if r["facility"]["id"] == ids["facility"]["FAC-01"])
    evidence = coordinator.get(f"/recommendations/{rec['id']}").json()["evidence"]
    blocked = next(item for item in evidence["rejected"] if item["facility_id"] == fac_d)
    assert blocked["feasible"] is False and blocked["quantity"] == 0
    assert blocked["legality_mode"] == "CROSS_ENTITY_BLOCKED"
    assert blocked["rejection_reasons"] == [REASON_BLOCKED]


def test_approval_rechecks_ownership_at_the_moment_of_approval(fresh, as_user, ids):
    """Ownership can change between proposal and approval; the approval re-validation must catch it."""
    coordinator, admin = as_user(COORDINATOR), as_user(ADMIN)
    as_user(PROCUREMENT).post("/pipeline/run")
    rec = next(
        r for r in coordinator.get("/recommendations", type="TRANSFER", limit=200).json()["items"]
        if r["facility"]["id"] == ids["facility"]["FAC-01"]
    )
    proposal = coordinator.post("/transfers", {"recommendation_id": rec["id"]}).json()
    assert proposal["legality_mode"] == "SAME_ENTITY"

    lakeside = _entities(admin)["Lakeside Mission Hospital Trust (Simulated)"]
    moved = admin.patch(f"/facilities/{ids['facility']['FAC-02']}", {"legal_entity_id": lakeside["id"]})
    assert moved.status_code == 200 and moved.json()["legal_entity_name"].startswith("Lakeside")

    blocked = as_user(NORTHFIELD_IM).post(f"/transfers/{proposal['id']}/approve")
    assert blocked.status_code == 422
    assert "TRANSFER_LEGALITY" in {c["code"] for c in blocked.json()["error"]["details"]["failed_checks"]}
    assert coordinator.get(f"/transfers/{proposal['id']}").json()["status"] == "PENDING_APPROVAL"


def test_a_facility_cannot_be_assigned_to_an_entity_that_does_not_exist(fresh, as_user, ids):
    response = as_user(ADMIN).patch(f"/facilities/{ids['facility']['FAC-02']}", {"legal_entity_id": 999999})
    assert response.status_code == 422


# --- Accuracy evidence ------------------------------------------------------------------------------


def test_backtest_summary_is_the_stored_backtest_not_a_re_estimate(seeded, as_user):
    api = as_user(COORDINATOR)
    summary = api.get("/backtest/summary").json()
    stored = api.get("/forecasts/accuracy").json()["backtest"]

    assert summary["simulated_data"] is True
    assert summary["production_method"] == stored["production_method"]
    assert summary["production"] == next(m for m in stored["methods"] if m["method"] == stored["production_method"])
    assert summary["methods"] == stored["methods"]
    assert summary["stockout_detection"] == stored["stockout_detection"]
    assert api.get("/analytics/dashboard").json()["kpis"]["forecast_wape"] == summary["production"]["wape"]

    d = summary["stockout_detection"]
    tp, fp, fn = d["true_positive"], d["false_positive"], d["false_negative"]
    if tp + fp:
        assert d["precision"] == pytest.approx(tp / (tp + fp), abs=1e-4)
    if tp + fn:
        assert d["recall"] == pytest.approx(tp / (tp + fn), abs=1e-4)
    assert 0 <= summary["production"]["wape"] and summary["production"]["series_evaluated"] > 0


def test_backtest_summary_requires_authentication(client):
    assert client.get("/api/v1/backtest/summary").status_code == 401
