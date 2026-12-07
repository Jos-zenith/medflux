"""Stock ledger operations. Every change to physical stock goes through this module.

Rules enforced here (and backed by database constraints):
- every quantity change writes an append-only ``stock_movements`` row with the resulting balance;
- batch rows are locked (SELECT … FOR UPDATE) before they are read for a change, so concurrent requests
  serialise; ORM version counters reject lost updates;
- stock can never go negative, expired batches cannot be consumed, reserved stock is not consumable.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.models import (
    ConsumptionRecord,
    InventoryBatch,
    StockMovement,
    StockPolicy,
    StockReservation,
)
from app.models.enums import ConsumptionSource, MovementType, ReservationKind, ReservationStatus
from app.services.audit import record_audit
from app.services.settings_service import get_simulation_date


def active_reserved(db: Session, batch_ids: list[int]) -> dict[int, int]:
    if not batch_ids:
        return {}
    rows = db.execute(
        select(StockReservation.batch_id, func.sum(StockReservation.quantity))
        .where(StockReservation.batch_id.in_(batch_ids), StockReservation.status == ReservationStatus.ACTIVE)
        .group_by(StockReservation.batch_id)
    )
    return {batch_id: int(total) for batch_id, total in rows}


def lock_batch(db: Session, batch_id: int) -> InventoryBatch:
    batch = db.scalar(select(InventoryBatch).where(InventoryBatch.id == batch_id).with_for_update(of=InventoryBatch))
    if batch is None:
        raise NotFoundError(f"Batch {batch_id} not found.")
    return batch


def apply_movement(
    db: Session,
    batch: InventoryBatch,
    *,
    movement_type: MovementType,
    quantity: int,
    business_date: date,
    user_id: int | None,
    reason: str,
    reference_type: str | None = None,
    reference_id: str | None = None,
) -> StockMovement:
    """Change a (locked) batch's quantity and append the ledger entry."""
    if quantity == 0:
        raise BusinessRuleViolation("A stock movement must change the quantity.")
    new_balance = batch.quantity + quantity
    if new_balance < 0:
        raise BusinessRuleViolation(
            f"Movement would make batch {batch.batch_no} negative ({batch.quantity} + {quantity}).",
            {"batch_id": batch.id, "balance": batch.quantity, "change": quantity},
        )
    batch.quantity = new_balance
    movement = StockMovement(
        batch_id=batch.id,
        facility_id=batch.facility_id,
        medicine_id=batch.medicine_id,
        movement_type=movement_type,
        quantity=quantity,
        balance_after=new_balance,
        business_date=business_date,
        reference_type=reference_type,
        reference_id=reference_id,
        reason=reason,
        performed_by=user_id,
    )
    db.add(movement)
    return movement


def ensure_formulary(db: Session, facility_id: int, medicine_id: int) -> StockPolicy:
    policy = db.scalar(
        select(StockPolicy).where(StockPolicy.facility_id == facility_id, StockPolicy.medicine_id == medicine_id)
    )
    if policy is None:
        raise BusinessRuleViolation("This medicine is not on the facility's formulary (no stock policy).")
    return policy


def consume_fefo(
    db: Session,
    *,
    facility_id: int,
    medicine_id: int,
    quantity: int,
    business_date: date,
    user_id: int | None,
    reason: str = "Dispensed",
) -> list[StockMovement]:
    """Deduct dispensed stock First-Expiry-First-Out across usable (unexpired, unreserved) batches."""
    if quantity <= 0:
        raise BusinessRuleViolation("Consumption quantity must be positive.")
    as_of = get_simulation_date(db)
    batches = list(
        db.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.facility_id == facility_id,
                InventoryBatch.medicine_id == medicine_id,
                InventoryBatch.quantity > 0,
                InventoryBatch.expiry_date > as_of,
            )
            .order_by(InventoryBatch.expiry_date, InventoryBatch.id)
            .with_for_update(of=InventoryBatch)
        )
    )
    reserved = active_reserved(db, [b.id for b in batches])
    usable = {b.id: b.quantity - reserved.get(b.id, 0) for b in batches}
    total_usable = sum(max(0, v) for v in usable.values())
    if total_usable < quantity:
        raise ConflictError(
            f"Insufficient usable stock: requested {quantity}, usable {total_usable}.",
            {"requested": quantity, "usable": total_usable},
        )
    movements = []
    remaining = quantity
    for batch in batches:
        take = min(max(0, usable[batch.id]), remaining)
        if take <= 0:
            continue
        movements.append(
            apply_movement(
                db, batch, movement_type=MovementType.CONSUMPTION, quantity=-take,
                business_date=business_date, user_id=user_id, reason=reason, reference_type="consumption",
            )
        )
        remaining -= take
        if remaining == 0:
            break
    return movements


def record_consumption(
    db: Session, *, facility_id: int, medicine_id: int, quantity: int, day: date, user_id: int | None
) -> dict:
    ensure_formulary(db, facility_id, medicine_id)
    as_of = get_simulation_date(db)
    if day > as_of:
        raise BusinessRuleViolation("Consumption cannot be recorded for a future date.")
    movements = consume_fefo(
        db, facility_id=facility_id, medicine_id=medicine_id, quantity=quantity, business_date=day, user_id=user_id
    )
    record = db.scalar(
        select(ConsumptionRecord)
        .where(
            ConsumptionRecord.facility_id == facility_id,
            ConsumptionRecord.medicine_id == medicine_id,
            ConsumptionRecord.date == day,
        )
        .with_for_update(of=ConsumptionRecord)
    )
    if record is None:
        record = ConsumptionRecord(
            facility_id=facility_id, medicine_id=medicine_id, date=day, quantity=quantity, source=ConsumptionSource.MANUAL
        )
        db.add(record)
    else:
        record.quantity += quantity
    db.flush()
    record_audit(
        db, user_id=user_id, action="CONSUMPTION_RECORDED", entity_type="consumption_record", entity_id=record.id,
        details={"facility_id": facility_id, "medicine_id": medicine_id, "quantity": quantity, "date": day.isoformat(),
                 "batches": [{"batch_id": m.batch_id, "quantity": -m.quantity} for m in movements]},
    )
    return {"record_id": record.id, "daily_total": record.quantity, "movements": movements}


def receive_batch(
    db: Session,
    *,
    facility_id: int,
    medicine_id: int,
    batch_no: str,
    manufacturing_date: date,
    expiry_date: date,
    quantity: int,
    unit_cost,
    user_id: int | None,
    movement_type: MovementType = MovementType.RECEIPT,
    reason: str = "Goods received",
    reference_type: str | None = None,
    reference_id: str | None = None,
    source_batch_id: int | None = None,
) -> tuple[InventoryBatch, StockMovement]:
    """Receive stock into a batch (creating it if this facility has not held it before)."""
    if quantity <= 0:
        raise BusinessRuleViolation("Received quantity must be positive.")
    if expiry_date <= manufacturing_date:
        raise BusinessRuleViolation("Expiry date must be after manufacturing date.")
    as_of = get_simulation_date(db)
    if expiry_date <= as_of:
        raise BusinessRuleViolation("Cannot receive stock that has already expired.")
    ensure_formulary(db, facility_id, medicine_id)
    batch = db.scalar(
        select(InventoryBatch)
        .where(
            InventoryBatch.facility_id == facility_id,
            InventoryBatch.medicine_id == medicine_id,
            InventoryBatch.batch_no == batch_no,
        )
        .with_for_update(of=InventoryBatch)
    )
    if batch is None:
        batch = InventoryBatch(
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_no=batch_no,
            manufacturing_date=manufacturing_date,
            expiry_date=expiry_date,
            quantity=0,
            unit_cost=unit_cost,
            received_date=as_of,
            source_batch_id=source_batch_id,
        )
        db.add(batch)
        db.flush()
    elif batch.expiry_date != expiry_date:
        raise ConflictError(f"Batch {batch_no} already exists at this facility with a different expiry date.")
    movement = apply_movement(
        db, batch, movement_type=movement_type, quantity=quantity, business_date=as_of, user_id=user_id,
        reason=reason, reference_type=reference_type, reference_id=reference_id,
    )
    return batch, movement


def manual_movement(
    db: Session, *, batch_id: int, movement_type: MovementType, quantity: int, reason: str, user_id: int | None
) -> StockMovement:
    """Adjustments and expiry write-offs recorded by authorised staff."""
    if movement_type not in (MovementType.ADJUSTMENT, MovementType.EXPIRY_WRITE_OFF):
        raise BusinessRuleViolation(
            "Only ADJUSTMENT and EXPIRY_WRITE_OFF can be recorded directly; consumption, receipts and transfers "
            "have their own workflows."
        )
    if not reason.strip():
        raise BusinessRuleViolation("A reason is required for manual stock movements.")
    batch = lock_batch(db, batch_id)
    as_of = get_simulation_date(db)
    if movement_type == MovementType.EXPIRY_WRITE_OFF:
        if batch.expiry_date > as_of:
            raise BusinessRuleViolation("Only expired batches can be written off as expired.")
        if quantity >= 0:
            raise BusinessRuleViolation("An expiry write-off must reduce stock (negative quantity).")
    if quantity < 0:
        reserved = active_reserved(db, [batch.id]).get(batch.id, 0)
        if batch.quantity + quantity < reserved:
            raise ConflictError(
                f"Adjustment would leave {batch.quantity + quantity} units, below {reserved} reserved units. "
                "Release the reservation first."
            )
    movement = apply_movement(
        db, batch, movement_type=movement_type, quantity=quantity, business_date=as_of, user_id=user_id,
        reason=reason, reference_type="manual",
    )
    db.flush()
    record_audit(
        db, user_id=user_id, action=f"STOCK_{movement_type.value}", entity_type="inventory_batch", entity_id=batch.id,
        details={"quantity": quantity, "balance_after": movement.balance_after, "reason": reason},
    )
    return movement


def create_reservation(
    db: Session, *, batch_id: int, quantity: int, reason: str, user_id: int | None,
    kind: ReservationKind = ReservationKind.CLINICAL_ALLOCATION, reference_type: str | None = None, reference_id: str | None = None,
) -> StockReservation:
    batch = lock_batch(db, batch_id)
    if batch.expiry_date <= get_simulation_date(db):
        raise BusinessRuleViolation("Expired stock cannot be reserved.")
    reserved = active_reserved(db, [batch.id]).get(batch.id, 0)
    if quantity <= 0 or batch.quantity - reserved < quantity:
        raise ConflictError(
            f"Only {batch.quantity - reserved} unreserved units remain in batch {batch.batch_no}.",
            {"available": batch.quantity - reserved, "requested": quantity},
        )
    reservation = StockReservation(
        batch_id=batch.id, facility_id=batch.facility_id, medicine_id=batch.medicine_id, quantity=quantity, kind=kind,
        status=ReservationStatus.ACTIVE, reason=reason, created_by=user_id, reference_type=reference_type, reference_id=reference_id,
    )
    db.add(reservation)
    db.flush()
    if kind == ReservationKind.CLINICAL_ALLOCATION:
        record_audit(db, user_id=user_id, action="RESERVATION_CREATED", entity_type="stock_reservation", entity_id=reservation.id,
                     details={"batch_id": batch.id, "quantity": quantity, "reason": reason})
    return reservation


def release_reservation(db: Session, *, reservation_id: int, user_id: int | None, reason: str) -> StockReservation:
    """Release a clinical allocation. Transfer commitments are released only through their proposal."""
    reservation = db.scalar(select(StockReservation).where(StockReservation.id == reservation_id).with_for_update(of=StockReservation))
    if reservation is None:
        raise NotFoundError(f"Reservation {reservation_id} not found.")
    if reservation.kind != ReservationKind.CLINICAL_ALLOCATION:
        raise BusinessRuleViolation("Transfer commitments are released by cancelling or completing the transfer.")
    if reservation.status != ReservationStatus.ACTIVE:
        raise ConflictError(f"Reservation is already {reservation.status.value.lower()}.")
    reservation.status = ReservationStatus.RELEASED
    reservation.resolved_at = datetime.now(UTC)
    db.flush()
    record_audit(db, user_id=user_id, action="RESERVATION_RELEASED", entity_type="stock_reservation",
                 entity_id=reservation.id, details={"batch_id": reservation.batch_id, "quantity": reservation.quantity, "reason": reason})
    return reservation
