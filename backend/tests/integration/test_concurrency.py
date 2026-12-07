"""Concurrent requests: row locks and state checks must let exactly one conflicting operation win."""

import threading

from sqlalchemy import func, select

from app.models import InventoryBatch, StockReservation
from app.models.enums import ReservationStatus
from tests.integration.helpers import ADMIN, COORDINATOR, NORTHFIELD_IM, PHARMACY


def _run_concurrently(*calls):
    barrier = threading.Barrier(len(calls))
    results: list = [None] * len(calls)

    def worker(index, call):
        barrier.wait()
        results[index] = call()

    threads = [threading.Thread(target=worker, args=(i, call)) for i, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    return results


def test_simultaneous_approvals_reserve_stock_once(fresh, as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    coordinator.post("/redistribution/run")
    rec = next(
        r for r in coordinator.get("/recommendations", type="TRANSFER", limit=200).json()["items"]
        if r["facility"]["id"] == ids["facility"]["FAC-01"] and r["medicine"]["id"] == ids["medicine"]["MED-003"]
    )
    proposal = coordinator.post("/transfers", {"recommendation_id": rec["id"]}).json()
    admin, northfield = as_user(ADMIN), as_user(NORTHFIELD_IM)

    responses = _run_concurrently(
        lambda: admin.post(f"/transfers/{proposal['id']}/approve"),
        lambda: northfield.post(f"/transfers/{proposal['id']}/approve"),
    )
    codes = sorted(r.status_code for r in responses)
    assert codes == [200, 409], [r.text for r in responses]
    reserved = db.scalar(
        select(func.sum(StockReservation.quantity)).where(
            StockReservation.reference_type == "transfer_proposal",
            StockReservation.reference_id == str(proposal["id"]),
            StockReservation.status == ReservationStatus.ACTIVE,
        )
    )
    assert reserved == proposal["quantity"]


def test_competing_consumption_never_drives_stock_negative(fresh, as_user, ids, db):
    pharmacy = as_user(PHARMACY)
    facility, medicine = ids["facility"]["FAC-01"], ids["medicine"]["MED-003"]
    usable = pharmacy.get("/inventory/series", facility_id=facility, medicine_id=medicine).json()["items"][0]["usable_stock"]
    assert usable > 2
    portion = usable // 2 + 1  # each request alone fits; both together do not

    responses = _run_concurrently(
        lambda: pharmacy.post("/consumption", {"facility_id": facility, "medicine_id": medicine, "quantity": portion}),
        lambda: pharmacy.post("/consumption", {"facility_id": facility, "medicine_id": medicine, "quantity": portion}),
    )
    codes = sorted(r.status_code for r in responses)
    assert codes == [201, 409], [r.text for r in responses]
    db.expire_all()
    assert db.scalar(select(func.min(InventoryBatch.quantity))) >= 0
    after = pharmacy.get("/inventory/series", facility_id=facility, medicine_id=medicine).json()["items"][0]["usable_stock"]
    assert after == usable - portion
