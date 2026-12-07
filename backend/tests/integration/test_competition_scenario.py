"""End-to-end competition scenario (PRD §Demo): three facilities, one medicine, one closed loop.

Facility A (Harbourview, FAC-01) is about to run out of Ceftriaxone; Facility B (Northfield, FAC-02) holds
surplus that will expire before it can use it; Facility C (FAC-03) is a monitor case. The platform must
predict the stock-out, recommend a constrained transfer, net it out of procurement, explain itself, let
people approve and complete it, then recalculate — and every step must be auditable.
"""

from tests.integration.helpers import COORDINATOR, NORTHFIELD_IM, PROCUREMENT, new_key

RISK_RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}


def _series(api, facility_id, medicine_id) -> dict:
    return api.get("/inventory/series", facility_id=facility_id, medicine_id=medicine_id).json()["items"][0]


def _expiring_surplus(api, facility_id, medicine_id) -> float:
    batches = api.get("/expiry/batches", facility_id=facility_id, limit=500).json()["items"]
    return sum(b["potential_surplus"] for b in batches if b["medicine_id"] == medicine_id and b["status"] != "EXPIRED")


def _open_rec(api, rec_type, facility_id, medicine_id):
    items = api.get("/recommendations", type=rec_type, facility_id=facility_id, medicine_id=medicine_id).json()["items"]
    return next((r for r in items if r["facility"]["id"] == facility_id), None)


def test_competition_scenario_end_to_end(fresh, as_user, ids):
    coordinator, procurement, northfield = as_user(COORDINATOR), as_user(PROCUREMENT), as_user(NORTHFIELD_IM)
    fac_a, fac_b, fac_c = ids["facility"]["FAC-01"], ids["facility"]["FAC-02"], ids["facility"]["FAC-03"]
    med = ids["medicine"]["MED-003"]

    # --- 1. The starting picture --------------------------------------------------------------
    dashboard = coordinator.get("/analytics/dashboard").json()
    assert dashboard["simulated_data"] is True
    flagged = {(r["facility_id"], r["medicine_id"]): r["risk_level"] for r in dashboard["at_risk"]}
    assert flagged.get((fac_a, med)) == "CRITICAL"

    a_before, b_before, c_before = (_series(coordinator, f, med) for f in (fac_a, fac_b, fac_c))
    assert a_before["risk_level"] == "CRITICAL" and a_before["days_until_stockout"] == 2
    assert b_before["risk_level"] == "LOW" and b_before["usable_stock"] > 3 * b_before["safety_stock"]
    assert c_before["risk_level"] == "MEDIUM"
    wastage_before = _expiring_surplus(coordinator, fac_b, med)
    assert wastage_before > 100, "Facility B must hold stock that will expire unused"

    # --- 2. One closed-loop run: forecast → redistribution → procurement ---------------------
    pipeline = procurement.post("/pipeline/run")
    assert pipeline.status_code == 201, pipeline.text
    assert pipeline.json()["procurement_run"] is not None

    transfer_rec = _open_rec(coordinator, "TRANSFER", fac_a, med)
    assert transfer_rec["source_facility"]["id"] == fac_b
    assert transfer_rec["quantity"] == 261 and transfer_rec["priority"] == "CRITICAL"
    evidence = coordinator.get(f"/recommendations/{transfer_rec['id']}").json()["evidence"]
    impact = evidence["candidate"]
    assert impact["recipient_impact"]["after"]["risk"] in ("LOW", "MEDIUM")
    assert impact["donor_impact"]["after"]["min_stock_window"] >= impact["donor_impact"]["after"]["safety_stock"]
    assert impact["donor_impact"]["projected_wastage_after"] < impact["donor_impact"]["projected_wastage_before"]
    # Facility C is monitored, not served: redistribution is proposed only at CRITICAL/HIGH risk.
    assert _open_rec(coordinator, "TRANSFER", fac_c, med) is None

    po_rec = _open_rec(procurement, "PROCUREMENT", fac_a, med)
    po_detail = procurement.get(f"/recommendations/{po_rec['id']}").json()["evidence"]
    assert po_rec["quantity"] == 334
    assert po_detail["net_order_if_transfer_approved"] == 73

    # --- 3. Explain it: deterministic brief, and the what-if comparison ----------------------
    brief = coordinator.post("/decisions/briefs", {"recommendation_id": transfer_rec["id"]})
    assert brief.status_code == 201, brief.text
    brief = brief.json()
    assert brief["generator"] == "DETERMINISTIC" and brief["content"]["simulated_data"] is True
    assert "261" in brief["content"]["recommended_action"]
    assert brief["content"]["evidence"], "every recommendation must carry evidence"

    what_if = coordinator.post("/simulation/evaluate", {"facility_id": fac_a, "medicine_id": med}).json()
    by_key = {s["key"]: s for s in what_if["scenarios"]}
    assert by_key["DO_NOTHING"]["recipient"]["unmet_demand_units"] > 0
    assert by_key["COMBINED"]["objective"] < by_key["DO_NOTHING"]["objective"]
    assert what_if["best_scenario"] == "COMBINED"

    # --- 4. People decide: propose → donor approves → coordinator completes ------------------
    proposal = coordinator.post("/transfers", {"recommendation_id": transfer_rec["id"]}, key=new_key())
    assert proposal.status_code == 201, proposal.text
    proposal = proposal.json()
    assert _series(coordinator, fac_a, med)["risk_level"] == "CRITICAL", "nothing moves before approval"

    approved = northfield.post(f"/transfers/{proposal['id']}/approve", key=new_key())
    assert approved.status_code == 200, approved.text
    completed = coordinator.post(f"/transfers/{proposal['id']}/complete", key=new_key())
    assert completed.status_code == 200, completed.text

    # --- 5. The loop closes: recalculated risk, wastage, procurement ------------------------
    a_after, b_after, c_after = (_series(coordinator, f, med) for f in (fac_a, fac_b, fac_c))
    assert RISK_RANK[a_after["risk_level"]] < RISK_RANK["HIGH"]
    assert a_after["usable_stock"] == a_before["usable_stock"] + 261
    assert b_after["usable_stock"] == b_before["usable_stock"] - 261
    assert b_after["usable_stock"] >= b_after["safety_stock"]
    assert b_after["physical_stock"] + a_after["physical_stock"] == b_before["physical_stock"] + a_before["physical_stock"]
    assert (c_after["usable_stock"], c_after["risk_level"]) == (c_before["usable_stock"], c_before["risk_level"])
    assert _expiring_surplus(coordinator, fac_b, med) < wastage_before

    outcome = coordinator.get(f"/transfers/{proposal['id']}").json()["outcome"]
    assert outcome["recipient"]["before"]["risk"] == "CRITICAL"
    assert outcome["recipient"]["after_completion"]["risk"] == a_after["risk_level"]

    procurement.post("/procurement/run")
    rerun = _open_rec(procurement, "PROCUREMENT", fac_a, med)
    assert rerun is None or rerun["quantity"] < po_rec["quantity"]

    # --- 6. Everything is on the record ------------------------------------------------------
    audit = coordinator.get("/audit-logs", entity_type="transfer_proposal", entity_id=str(proposal["id"]), limit=50).json()
    actions = {row["action"] for row in audit["items"]}
    assert {"TRANSFER_PROPOSED", "TRANSFER_APPROVED", "TRANSFER_COMPLETED"} <= actions
    assert coordinator.get("/audit-logs", action="DECISION_BRIEF_GENERATED").json()["total"] >= 1
