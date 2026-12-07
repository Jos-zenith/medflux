"""Closed-loop behaviour, data-quality signals, expiry intelligence, simulator isolation and settings."""

from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import InventoryBatch, Recommendation, StockMovement, StockReservation
from tests.integration.helpers import ADMIN, COORDINATOR, PHARMACY

RISK_RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}


def _fingerprint(db) -> tuple:
    db.expire_all()
    return (
        db.scalar(select(func.sum(InventoryBatch.quantity))),
        db.scalar(select(func.count()).select_from(StockMovement)),
        db.scalar(select(func.count()).select_from(StockReservation)),
        db.scalar(select(func.count()).select_from(Recommendation)),
    )


def test_consumption_spike_updates_forecast_and_risk(fresh, as_user, ids):
    pharmacy = as_user(PHARMACY)
    facility = ids["facility"]["FAC-04"]
    candidates = pharmacy.get("/inventory/series", facility_id=facility, risk="LOW", sort="cover").json()["items"]
    series = next(s for s in candidates if s["forecast_daily_demand"] >= 5 and s["usable_stock"] > 40 * s["forecast_daily_demand"])
    spike = int(series["forecast_daily_demand"] * 12)
    yesterday = (date.fromisoformat(pharmacy.get("/system/status").json()["simulation_date"]) - timedelta(days=1)).isoformat()

    response = pharmacy.post(
        "/consumption",
        {"facility_id": facility, "medicine_id": series["medicine_id"], "quantity": spike, "date": yesterday},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    before, after = body["series_before"], body["series_after"]
    assert after["usable_stock"] == before["usable_stock"] - spike
    assert after["forecast_daily_demand"] > before["forecast_daily_demand"]
    assert "DEMAND_SPIKE" in after["flag_codes"]
    assert after["days_of_cover"] < before["days_of_cover"]
    assert RISK_RANK[after["risk_level"]] >= RISK_RANK[before["risk_level"]]
    # The ledger recorded FEFO deductions for exactly the dispensed quantity.
    assert sum(b["quantity"] for b in body["batches"]) == spike


def test_future_consumption_is_rejected(as_user, ids):
    pharmacy = as_user(PHARMACY)
    tomorrow = (date.fromisoformat(pharmacy.get("/system/status").json()["simulation_date"]) + timedelta(days=1)).isoformat()
    response = pharmacy.post(
        "/consumption",
        {"facility_id": ids["facility"]["FAC-01"], "medicine_id": ids["medicine"]["MED-003"], "quantity": 1, "date": tomorrow},
    )
    assert response.status_code == 422


def test_missing_records_lower_confidence_and_are_flagged(as_user, ids):
    admin = as_user(ADMIN)
    rows = admin.get(
        "/stockout-risks", facility_id=ids["facility"]["FAC-09"], medicine_id=ids["medicine"]["MED-016"]
    ).json()["items"]
    assert rows and "MISSING_DATA" in rows[0]["flag_codes"]
    assert rows[0]["confidence"] in ("MEDIUM", "LOW")
    detail = admin.get(f"/stockout-risks/{rows[0]['snapshot_id']}").json()
    assert detail["data_quality"]["missing_days_30"] >= 3
    trend = admin.get(
        "/consumption/trend", facility_id=ids["facility"]["FAC-09"], medicine_id=ids["medicine"]["MED-016"]
    ).json()
    assert trend["missing_days"] > 0
    assert any(point["quantity"] is None for point in trend["points"]), "gaps must be null, never zero"


def test_stockout_detail_exposes_the_calculation(as_user, ids):
    admin = as_user(ADMIN)
    row = admin.get(
        "/stockout-risks", facility_id=ids["facility"]["FAC-01"], medicine_id=ids["medicine"]["MED-003"]
    ).json()["items"][0]
    assert row["risk_level"] == "CRITICAL"
    calc = admin.get(f"/stockout-risks/{row['snapshot_id']}").json()["calculation"]
    usable = calc["usable_stock"]
    assert usable["value"] == usable["physical_non_expired"] - usable["reserved_clinical"] - usable["committed_outbound"]
    assert calc["days_of_stock_cover"]["value"] == usable["value"] / calc["forecast"]["daily_demand"]
    assert calc["projection"]["stockout_date"] == row["projected_stockout_date"]
    assert len(calc["trajectory"]) > 0


def test_expiring_donor_batch_lists_eligible_recipients(as_user, ids):
    admin = as_user(ADMIN)
    batches = admin.get("/expiry/batches", facility_id=ids["facility"]["FAC-02"]).json()["items"]
    ceftriaxone = next(b for b in batches if b["medicine_id"] == ids["medicine"]["MED-003"] and b["potential_surplus"] > 0)
    assert ceftriaxone["status"] in ("CRITICAL", "HIGH", "MEDIUM")
    assert ceftriaxone["expected_consumption"] + ceftriaxone["potential_surplus"] <= ceftriaxone["quantity"] + 0.01
    detail = admin.get(f"/expiry/batches/{ceftriaxone['batch_id']}").json()
    recipients = {r["facility_id"]: r for r in detail["eligible_recipients"]}
    assert recipients[ids["facility"]["FAC-01"]]["feasible"]


def test_expiry_batch_can_be_proposed_as_wastage_prevention(fresh, as_user, ids):
    """A recipient the expiry engine marks feasible accepts a manual WASTAGE_PREVENTION proposal for that exact batch."""
    coordinator = as_user(COORDINATOR)
    batches = coordinator.get("/expiry/batches", facility_id=ids["facility"]["FAC-02"], status=["HIGH", "MEDIUM"]).json()["items"]
    batch = max(batches, key=lambda b: b["potential_surplus"])
    detail = coordinator.get(f"/expiry/batches/{batch['batch_id']}").json()
    recipient = next(r for r in detail["eligible_recipients"] if r["feasible"])

    body = {
        "source_facility_id": batch["facility_id"], "destination_facility_id": recipient["facility_id"],
        "medicine_id": batch["medicine_id"], "quantity": recipient["proposed_quantity"],
        "mode": "WASTAGE_PREVENTION", "batch_id": batch["batch_id"],
    }
    response = coordinator.post("/transfers", body)
    assert response.status_code == 201, response.text
    proposal = response.json()
    assert proposal["mode"] == "WASTAGE_PREVENTION"
    assert proposal["status"] == "PENDING_APPROVAL"
    assert {item["batch_id"] for item in proposal["items"]} == {batch["batch_id"]}
    assert 0 < proposal["quantity"] <= recipient["proposed_quantity"]

    rejected = coordinator.post("/transfers", {"recommendation_id": 1, "batch_id": batch["batch_id"]})
    assert rejected.status_code == 422


def test_simulation_never_mutates_inventory(as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    before = _fingerprint(db)
    result = coordinator.post(
        "/simulation/evaluate",
        {
            "facility_id": ids["facility"]["FAC-01"],
            "medicine_id": ids["medicine"]["MED-003"],
            "overrides": {"recipient_demand_multiplier": 2.0, "donor_expiry_shift_days": -10, "transfer_quantity": 300},
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["simulated"] is True
    keys = {s["key"] for s in body["scenarios"]}
    assert {"DO_NOTHING", "REDISTRIBUTE", "PROCURE", "COMBINED"} <= keys
    scenarios = coordinator.get("/simulation/scenarios").json()
    assert scenarios["total"] == 20
    run = coordinator.post(f"/simulation/scenarios/{scenarios['items'][0]['id']}/run")
    assert run.status_code == 200 and run.json()["best_scenario"]
    assert _fingerprint(db) == before


def test_simulation_is_reproducible(as_user, ids):
    coordinator = as_user(COORDINATOR)
    payload = {"facility_id": ids["facility"]["FAC-05"], "medicine_id": ids["medicine"]["MED-028"], "overrides": {"horizon_days": 45}}
    first = coordinator.post("/simulation/evaluate", payload).json()
    second = coordinator.post("/simulation/evaluate", payload).json()
    for body in (first, second):
        body.pop("duration_ms")
    assert first == second


def test_threshold_change_recalculates_risk(fresh, as_user, ids):
    admin = as_user(ADMIN)
    settings = admin.get("/settings").json()
    params = settings["engine_parameters"]
    params["risk"]["critical_max_days"] = 1
    updated = admin.put("/settings/engine-parameters", {"engine_parameters": params})
    assert updated.status_code == 200, updated.text
    row = admin.get("/stockout-risks", facility_id=ids["facility"]["FAC-01"], medicine_id=ids["medicine"]["MED-003"]).json()["items"][0]
    assert row["days_until_stockout"] == 2 and row["risk_level"] == "HIGH"
    audit = admin.get("/audit-logs", action="SETTINGS_UPDATED").json()["items"][0]
    assert audit["details"]["risk"]["critical_max_days"] == {"from": 3, "to": 1}
