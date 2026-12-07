"""Redistribution workflow: recommendation → proposal → approval → completion, with ledger consistency."""

from sqlalchemy import func, select

from app.models import InventoryBatch, StockMovement, StockReservation, TransferProposal
from app.models.enums import MovementType, ReservationKind, ReservationStatus
from tests.integration.helpers import ADMIN, COORDINATOR, HARBOURVIEW_IM, NORTHFIELD_IM, new_key


def _stock_fingerprint(db) -> tuple:
    db.expire_all()
    return (
        db.scalar(select(func.sum(InventoryBatch.quantity))),
        db.scalar(select(func.count()).select_from(StockMovement)),
        db.scalar(select(func.count()).select_from(StockReservation).where(StockReservation.status == ReservationStatus.ACTIVE)),
    )


def _ceftriaxone_recommendation(api, ids) -> dict:
    result = api.post("/redistribution/run")
    assert result.status_code == 201, result.text
    recs = api.get("/recommendations", type="TRANSFER", limit=200).json()["items"]
    return next(
        r for r in recs
        if r["facility"]["id"] == ids["facility"]["FAC-01"] and r["medicine"]["id"] == ids["medicine"]["MED-003"]
    )


def _series(api, facility_id: int, medicine_id: int) -> dict:
    rows = api.get("/inventory/series", facility_id=facility_id, medicine_id=medicine_id).json()["items"]
    assert len(rows) == 1
    return rows[0]


def test_engine_recommends_constrained_transfer_without_moving_stock(as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    before = _stock_fingerprint(db)
    rec = _ceftriaxone_recommendation(coordinator, ids)
    assert rec["source_facility"]["id"] == ids["facility"]["FAC-02"]
    assert rec["quantity"] == 261
    assert rec["priority"] == "CRITICAL"
    detail = coordinator.get(f"/recommendations/{rec['id']}").json()
    candidate = detail["evidence"]["candidate"]
    assert all(check["passed"] for check in candidate["checks"])
    components = candidate["components"]
    assert candidate["quantity"] == min(components[k] for k in ("donor_surplus", "recipient_need", "expiry_safe", "logistics_cap"))
    assert candidate["binding_constraint"] == "recipient_need"
    assert candidate["donor_impact"]["after"]["min_stock_window"] >= candidate["donor_impact"]["after"]["safety_stock"]
    assert _stock_fingerprint(db) == before, "a recommendation must never move or reserve stock"


def test_full_lifecycle_with_idempotency_scope_and_ledger(fresh, as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    rec = _ceftriaxone_recommendation(coordinator, ids)
    fac_a, fac_b, med = ids["facility"]["FAC-01"], ids["facility"]["FAC-02"], ids["medicine"]["MED-003"]
    donor_before = _series(coordinator, fac_b, med)
    stock_before = _stock_fingerprint(db)

    # Create (idempotent): a retried request with the same key returns the same proposal.
    key = new_key()
    created = coordinator.post("/transfers", {"recommendation_id": rec["id"]}, key=key)
    assert created.status_code == 201, created.text
    proposal = created.json()
    replay = coordinator.post("/transfers", {"recommendation_id": rec["id"]}, key=key)
    assert replay.status_code == 201 and replay.json()["id"] == proposal["id"]
    assert db.scalar(select(func.count()).select_from(TransferProposal).where(TransferProposal.recommendation_id == rec["id"])) == 1
    assert proposal["status"] == "PENDING_APPROVAL"
    assert proposal["quantity"] == 261
    assert sum(item["quantity"] for item in proposal["items"]) == 261
    # A second proposal from the same (now accepted) recommendation is refused.
    assert coordinator.post("/transfers", {"recommendation_id": rec["id"]}).status_code == 409
    assert _stock_fingerprint(db) == stock_before, "a pending proposal must not move or reserve stock"

    # Approval is the donor's decision: the recipient's manager cannot approve.
    harbourview = as_user(HARBOURVIEW_IM)
    assert harbourview.post(f"/transfers/{proposal['id']}/approve").status_code == 403

    northfield = as_user(NORTHFIELD_IM)
    approve_key = new_key()
    approved = northfield.post(f"/transfers/{proposal['id']}/approve", key=approve_key)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert all(c["passed"] for c in approved.json()["approval_validation"]["checks"])
    # Replaying the same approval returns the stored response; a new approval attempt conflicts.
    assert northfield.post(f"/transfers/{proposal['id']}/approve", key=approve_key).json() == approved.json()
    second = northfield.post(f"/transfers/{proposal['id']}/approve", key=new_key())
    assert second.status_code == 409

    reservations = list(db.scalars(select(StockReservation).where(
        StockReservation.reference_type == "transfer_proposal", StockReservation.reference_id == str(proposal["id"]))))
    assert sum(r.quantity for r in reservations) == 261
    assert all(r.kind == ReservationKind.TRANSFER_COMMITMENT and r.status == ReservationStatus.ACTIVE for r in reservations)
    donor_reserved = _series(coordinator, fac_b, med)
    assert donor_reserved["usable_stock"] == donor_before["usable_stock"] - 261
    assert donor_reserved["physical_stock"] == donor_before["physical_stock"], "approval reserves but does not move stock"

    # Completion writes paired ledger entries and fulfils the reservations.
    completed = coordinator.post(f"/transfers/{proposal['id']}/complete", key=new_key())
    assert completed.status_code == 200, completed.text
    body = completed.json()
    assert body["status"] == "COMPLETED"
    db.expire_all()
    movements = list(db.scalars(select(StockMovement).where(
        StockMovement.reference_type == "transfer_proposal", StockMovement.reference_id == str(proposal["id"]))))
    out_total = sum(-m.quantity for m in movements if m.movement_type == MovementType.TRANSFER_OUT)
    in_total = sum(m.quantity for m in movements if m.movement_type == MovementType.TRANSFER_IN)
    assert out_total == in_total == 261
    assert {m.facility_id for m in movements if m.movement_type == MovementType.TRANSFER_IN} == {fac_a}
    assert all(r.status == ReservationStatus.FULFILLED for r in db.scalars(select(StockReservation).where(
        StockReservation.reference_id == str(proposal["id"]), StockReservation.reference_type == "transfer_proposal")))

    # Ledger consistency: every touched batch's movements sum to its quantity; total network stock is conserved.
    for batch_id in {m.batch_id for m in movements}:
        ledger_sum = db.scalar(select(func.sum(StockMovement.quantity)).where(StockMovement.batch_id == batch_id))
        assert ledger_sum == db.get(InventoryBatch, batch_id).quantity
    assert _stock_fingerprint(db)[0] == stock_before[0]

    # Closed loop: recalculated risk after completion, recorded in the outcome.
    recipient_after = _series(coordinator, fac_a, med)
    assert recipient_after["risk_level"] in ("LOW", "MEDIUM")
    outcome = coordinator.get(f"/transfers/{proposal['id']}").json()["outcome"]
    assert outcome["recipient"]["before"]["risk"] == "CRITICAL"
    assert outcome["recipient"]["after_completion"]["risk"] == recipient_after["risk_level"]
    donor_after = _series(coordinator, fac_b, med)
    assert donor_after["usable_stock"] >= donor_after["safety_stock"]

    # Terminal state.
    assert coordinator.post(f"/transfers/{proposal['id']}/cancel", {"reason": "too late"}).status_code == 409


def test_reject_requires_reason_and_is_final(fresh, as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    rec = _ceftriaxone_recommendation(coordinator, ids)
    proposal = coordinator.post("/transfers", {"recommendation_id": rec["id"]}).json()
    admin = as_user(ADMIN)
    assert admin.post(f"/transfers/{proposal['id']}/reject", {}).status_code == 422
    rejected = admin.post(f"/transfers/{proposal['id']}/reject", {"reason": "Donor stock earmarked for outreach"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert rejected.json()["rejection_reason"] == "Donor stock earmarked for outreach"
    assert admin.post(f"/transfers/{proposal['id']}/approve").status_code == 409


def test_cancel_after_approval_releases_reservations(fresh, as_user, ids, db):
    coordinator = as_user(COORDINATOR)
    rec = _ceftriaxone_recommendation(coordinator, ids)
    fac_b, med = ids["facility"]["FAC-02"], ids["medicine"]["MED-003"]
    usable_before = _series(coordinator, fac_b, med)["usable_stock"]
    proposal = coordinator.post("/transfers", {"recommendation_id": rec["id"]}).json()
    assert as_user(NORTHFIELD_IM).post(f"/transfers/{proposal['id']}/approve").status_code == 200
    assert _series(coordinator, fac_b, med)["usable_stock"] == usable_before - proposal["quantity"]
    cancelled = coordinator.post(f"/transfers/{proposal['id']}/cancel", {"reason": "Vehicle unavailable"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert _series(coordinator, fac_b, med)["usable_stock"] == usable_before
    db.expire_all()
    assert all(r.status == ReservationStatus.RELEASED for r in db.scalars(select(StockReservation).where(
        StockReservation.reference_id == str(proposal["id"]), StockReservation.reference_type == "transfer_proposal")))


def test_manual_proposal_breaching_donor_safety_stock_is_refused(as_user, ids):
    admin = as_user(ADMIN)
    response = admin.post(
        "/transfers",
        {
            "source_facility_id": ids["facility"]["FAC-02"],
            "destination_facility_id": ids["facility"]["FAC-01"],
            "medicine_id": ids["medicine"]["MED-003"],
            "quantity": 600,
        },
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "BUSINESS_RULE_VIOLATION"
    failed = {check["code"] for check in error["details"]["failed_checks"]}
    assert "DONOR_SAFETY_STOCK" in failed


def test_append_only_ledger_is_enforced_by_the_database(db):
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    movement_id = db.scalar(select(StockMovement.id).limit(1))
    with pytest.raises(DBAPIError):
        db.execute(text("UPDATE stock_movements SET quantity = quantity + 1 WHERE id = :id"), {"id": movement_id})
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM stock_movements WHERE id = :id"), {"id": movement_id})
    db.rollback()
