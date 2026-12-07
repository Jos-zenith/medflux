"""Procurement: recommendations, redistribution-first offsets, duplicate prevention and receipt into stock."""

import math

from sqlalchemy import select

from app.models import StockMovement
from app.models.enums import MovementType
from tests.integration.helpers import COORDINATOR, PROCUREMENT, new_key


def _rec_for(api, facility_id, medicine_id):
    items = api.get("/recommendations", type="PROCUREMENT", limit=500).json()["items"]
    return next((r for r in items if r["facility"]["id"] == facility_id and r["medicine"]["id"] == medicine_id), None)


def test_redistribution_is_considered_before_procurement(fresh, as_user, ids):
    coordinator, procurement = as_user(COORDINATOR), as_user(PROCUREMENT)
    fac_a, med = ids["facility"]["FAC-01"], ids["medicine"]["MED-003"]
    coordinator.post("/redistribution/run")
    run = procurement.post("/procurement/run").json()["run"]
    assert run["summary"]["units_coverable_by_redistribution"] > 0
    rec = _rec_for(procurement, fac_a, med)
    detail = procurement.get(f"/recommendations/{rec['id']}").json()
    calc = detail["evidence"]["calculation"]
    # Qty = max(0, Target − Position), rounded up; Position already nets reserved, committed and expiring stock.
    raw = calc["target_stock"]["value"] - calc["inventory_position"]["value"]
    assert abs(calc["reorder_quantity"]["raw"] - raw) < 0.05
    assert rec["quantity"] == calc["reorder_quantity"]["value"] == math.ceil(calc["reorder_quantity"]["raw"] - 1e-9)
    assert detail["evidence"]["net_order_if_transfer_approved"] < rec["quantity"]


def test_order_lifecycle_prevents_duplicates_and_receives_into_ledger(fresh, as_user, ids, db):
    procurement = as_user(PROCUREMENT)
    fac_a, med = ids["facility"]["FAC-01"], ids["medicine"]["MED-003"]
    procurement.post("/procurement/run")
    rec = _rec_for(procurement, fac_a, med)
    assert rec is not None and rec["priority"] == "CRITICAL"

    key = new_key()
    created = procurement.post("/procurement/orders", {"recommendation_id": rec["id"]}, key=key)
    assert created.status_code == 201, created.text
    order = created.json()
    assert order["status"] == "SUBMITTED"
    assert order["items"][0]["quantity"] == rec["quantity"]
    assert procurement.post("/procurement/orders", {"recommendation_id": rec["id"]}, key=key).json()["id"] == order["id"]
    assert procurement.post("/procurement/orders", {"recommendation_id": rec["id"]}).status_code == 409

    # The open order now counts as inbound supply: a re-run does not recommend ordering again.
    rerun = procurement.post("/procurement/run").json()
    again = _rec_for(procurement, fac_a, med)
    assert again is None or again["quantity"] < rec["quantity"]
    assert rerun["run"]["summary"]["recommendations"] >= 0

    received = procurement.patch(f"/procurement/orders/{order['id']}", {"status": "RECEIVED"}, key=new_key())
    assert received.status_code == 200, received.text
    assert received.json()["items"][0]["received_quantity"] == rec["quantity"]
    receipts = list(db.scalars(select(StockMovement).where(
        StockMovement.reference_type == "purchase_order", StockMovement.reference_id == str(order["id"]))))
    assert len(receipts) == 1 and receipts[0].movement_type == MovementType.RECEIPT
    assert receipts[0].quantity == rec["quantity"]

    assert procurement.patch(f"/procurement/orders/{order['id']}", {"status": "CANCELLED"}).status_code == 409


def test_manual_order_requires_formulary_item(as_user, ids):
    procurement = as_user(PROCUREMENT)
    facility = ids["facility"]["FAC-10"]
    stocked = {p["medicine_id"] for p in procurement.get("/stock-policies", facility_id=facility).json()}
    off_formulary = next(m for m in sorted(ids["medicine"].values()) if m not in stocked)
    response = procurement.post(
        "/procurement/orders", {"facility_id": facility, "items": [{"medicine_id": off_formulary, "quantity": 10}]}
    )
    assert response.status_code == 422
    assert "formulary" in response.json()["error"]["message"]
