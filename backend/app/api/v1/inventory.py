"""Inventory series, batches, the stock ledger, reservations and consumption.

Every stock-changing endpoint writes through ``services.inventory_ledger`` (row locks, append-only ledger),
accepts an ``Idempotency-Key`` header, and refreshes forecasts so risk reflects the change immediately.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import (
    AuthUser,
    CurrentUser,
    DbSession,
    IdempotencyKey,
    Paging,
    ensure_facility_scope,
    require,
)
from app.api.serializers import batches_out, movements_out, order_out, proposal_out, reservation_out
from app.core.errors import NotFoundError
from app.core.permissions import CONSUMPTION_WRITE, INVENTORY_WRITE
from app.models import ConsumptionRecord, ForecastSnapshot, InventoryBatch, Medicine, StockMovement, StockReservation
from app.models.enums import ExpiryRisk, MovementType, RiskLevel
from app.schemas.common import Page, ReasonRequest
from app.schemas.inventory import (
    BatchOut,
    ConsumptionBulkCreate,
    ConsumptionCreate,
    ConsumptionOut,
    MovementCreate,
    MovementOut,
    ReceiptCreate,
    ReservationCreate,
    ReservationOut,
)
from app.services import inventory_ledger
from app.services.analytics import _names, snapshot_row
from app.services.audit import record_audit
from app.services.forecasting import run_forecasts
from app.services.idempotency import run_idempotent
from app.services.inventory_queries import consumption_series, latest_series, series_detail
from app.services.settings_service import get_engine_parameters, get_simulation_date

router = APIRouter(tags=["inventory"])


def _series_row(db, facility_id: int, medicine_id: int, run_id: int) -> dict | None:
    snapshot = db.scalar(
        select(ForecastSnapshot).where(
            ForecastSnapshot.run_id == run_id,
            ForecastSnapshot.facility_id == facility_id,
            ForecastSnapshot.medicine_id == medicine_id,
        )
    )
    if snapshot is None:
        return None
    facilities, medicines = _names(db)
    return snapshot_row(snapshot, facilities, medicines)


# --- Series ---------------------------------------------------------------------------------------


@router.get("/inventory/series", summary="Stock position and risk for every facility × medicine")
def list_series(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    risk: Annotated[list[RiskLevel] | None, Query()] = None,
    confidence: str | None = None,
    below_safety_stock: bool | None = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    sort: Annotated[str, Query(pattern="^(risk|days|facility|medicine|cover)$")] = "risk",
) -> dict[str, Any]:
    rows, run = latest_series(
        db, facility_id=facility_id, medicine_id=medicine_id, risk=risk, confidence=confidence,
        below_safety_stock=below_safety_stock, q=q, sort=sort,
    )
    return {
        "items": rows[paging.offset : paging.offset + paging.limit],
        "total": len(rows),
        "limit": paging.limit,
        "offset": paging.offset,
        "forecast_run_id": run.id,
        "as_of": run.as_of_date.isoformat(),
        "simulated_data": True,
    }


@router.get("/inventory/series/{series_id}", summary="One series: batches, ledger, consumption, forecast and risk history")
def get_series(series_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    detail = series_detail(db, series_id)
    params = get_engine_parameters(db)
    as_of = get_simulation_date(db)
    detail["batches"] = [b.model_dump(mode="json") for b in batches_out(db, detail["batches"], as_of, params.expiry)]
    detail["movements"] = [m.model_dump(mode="json") for m in movements_out(db, detail["movements"])]
    batch_numbers = {b["id"]: b["batch_no"] for b in detail["batches"]}
    detail["reservations"] = [
        reservation_out(r, batch_numbers.get(r.batch_id, "?")).model_dump(mode="json") for r in detail["reservations"]
    ]
    detail["transfers"] = [proposal_out(t).model_dump(mode="json") for t in detail["transfers"]]
    detail["simulated_data"] = True
    return detail


# --- Batches --------------------------------------------------------------------------------------


@router.get("/inventory/batches", response_model=Page[BatchOut])
def list_batches(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    expiry_status: ExpiryRisk | None = None,
    include_empty: bool = False,
    q: Annotated[str | None, Query(max_length=60)] = None,
) -> Page[BatchOut]:
    params = get_engine_parameters(db)
    as_of = get_simulation_date(db)
    query = select(InventoryBatch).join(Medicine, Medicine.id == InventoryBatch.medicine_id)
    if facility_id is not None:
        query = query.where(InventoryBatch.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(InventoryBatch.medicine_id == medicine_id)
    if not include_empty:
        query = query.where(InventoryBatch.quantity > 0)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(InventoryBatch.batch_no.ilike(like) | Medicine.generic_name.ilike(like))
    if expiry_status is not None:
        e = params.expiry
        bounds = {
            ExpiryRisk.EXPIRED: (None, 0),
            ExpiryRisk.CRITICAL: (1, e.critical_max_days),
            ExpiryRisk.HIGH: (e.critical_max_days + 1, e.high_max_days),
            ExpiryRisk.MEDIUM: (e.high_max_days + 1, e.medium_max_days),
            ExpiryRisk.NORMAL: (e.medium_max_days + 1, None),
        }[expiry_status]
        if bounds[0] is not None:
            query = query.where(InventoryBatch.expiry_date >= as_of + timedelta(days=bounds[0]))
        if bounds[1] is not None:
            query = query.where(InventoryBatch.expiry_date <= as_of + timedelta(days=bounds[1]))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(db.scalars(query.order_by(InventoryBatch.expiry_date, InventoryBatch.id).limit(paging.limit).offset(paging.offset)))
    return Page(items=batches_out(db, rows, as_of, params.expiry), total=total, limit=paging.limit, offset=paging.offset)


@router.get("/inventory/batches/{batch_id}", summary="Batch with its full ledger and reservations")
def get_batch(batch_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    batch = db.get(InventoryBatch, batch_id)
    if batch is None:
        raise NotFoundError(f"Batch {batch_id} not found.")
    params = get_engine_parameters(db)
    as_of = get_simulation_date(db)
    ledger = list(db.scalars(select(StockMovement).where(StockMovement.batch_id == batch_id).order_by(StockMovement.id)))
    reservations = db.scalars(select(StockReservation).where(StockReservation.batch_id == batch_id).order_by(StockReservation.id))
    balance_check = sum(m.quantity for m in ledger)
    return {
        "batch": batches_out(db, [batch], as_of, params.expiry)[0].model_dump(mode="json"),
        "ledger": [m.model_dump(mode="json") for m in movements_out(db, ledger)],
        "ledger_balance": balance_check,
        "ledger_consistent": balance_check == batch.quantity,
        "reservations": [reservation_out(r, batch.batch_no).model_dump(mode="json") for r in reservations],
    }


# --- Ledger ---------------------------------------------------------------------------------------


@router.get("/inventory/movements", response_model=Page[MovementOut], summary="Append-only stock ledger")
def list_movements(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    batch_id: int | None = None,
    movement_type: MovementType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[MovementOut]:
    query = select(StockMovement)
    if facility_id is not None:
        query = query.where(StockMovement.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(StockMovement.medicine_id == medicine_id)
    if batch_id is not None:
        query = query.where(StockMovement.batch_id == batch_id)
    if movement_type is not None:
        query = query.where(StockMovement.movement_type == movement_type)
    if date_from is not None:
        query = query.where(StockMovement.business_date >= date_from)
    if date_to is not None:
        query = query.where(StockMovement.business_date <= date_to)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(db.scalars(query.order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc()).limit(paging.limit).offset(paging.offset)))
    return Page(items=movements_out(db, rows), total=total, limit=paging.limit, offset=paging.offset)


@router.post("/inventory/movements", status_code=status.HTTP_201_CREATED, summary="Record an adjustment or expiry write-off")
def create_movement(
    body: MovementCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(INVENTORY_WRITE))],
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    batch = db.get(InventoryBatch, body.batch_id)
    if batch is None:
        raise NotFoundError(f"Batch {body.batch_id} not found.")
    ensure_facility_scope(current, batch.facility_id, "adjust stock")

    def operation() -> dict:
        movement = inventory_ledger.manual_movement(
            db, batch_id=body.batch_id, movement_type=MovementType(body.movement_type), quantity=body.quantity,
            reason=body.reason, user_id=current.id,
        )
        db.flush()
        run = run_forecasts(db, user_id=current.id, trigger=f"STOCK_{body.movement_type}:{body.batch_id}")
        return {
            "movement": movements_out(db, [movement])[0],
            "series": _series_row(db, movement.facility_id, movement.medicine_id, run.id),
        }

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /inventory/movements",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


@router.post("/inventory/receipts", status_code=status.HTTP_201_CREATED, summary="Receive stock into a batch")
def receive_stock(
    body: ReceiptCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(INVENTORY_WRITE))],
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    ensure_facility_scope(current, body.facility_id, "receive stock")
    medicine = db.get(Medicine, body.medicine_id)
    if medicine is None:
        raise NotFoundError(f"Medicine {body.medicine_id} not found.")

    def operation() -> dict:
        batch, movement = inventory_ledger.receive_batch(
            db, facility_id=body.facility_id, medicine_id=body.medicine_id, batch_no=body.batch_no.strip(),
            manufacturing_date=body.manufacturing_date, expiry_date=body.expiry_date, quantity=body.quantity,
            unit_cost=Decimal(str(body.unit_cost)) if body.unit_cost is not None else medicine.unit_cost,
            user_id=current.id, reason=body.reason, reference_type="manual_receipt",
        )
        if body.storage_location:
            batch.storage_location = body.storage_location
        db.flush()
        record_audit(
            db, user_id=current.id, action="STOCK_RECEIVED", entity_type="inventory_batch", entity_id=batch.id,
            details={"quantity": body.quantity, "batch_no": batch.batch_no, "expiry_date": body.expiry_date.isoformat()},
        )
        run = run_forecasts(db, user_id=current.id, trigger=f"STOCK_RECEIVED:{batch.id}")
        return {
            "movement": movements_out(db, [movement])[0],
            "series": _series_row(db, body.facility_id, body.medicine_id, run.id),
        }

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /inventory/receipts",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


# --- Reservations ---------------------------------------------------------------------------------


@router.get("/inventory/reservations", response_model=list[ReservationOut])
def list_reservations(
    db: DbSession, _: AuthUser, facility_id: int | None = None, medicine_id: int | None = None, active_only: bool = True
) -> list[ReservationOut]:
    query = select(StockReservation, InventoryBatch.batch_no).join(InventoryBatch, InventoryBatch.id == StockReservation.batch_id)
    if facility_id is not None:
        query = query.where(StockReservation.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(StockReservation.medicine_id == medicine_id)
    if active_only:
        query = query.where(StockReservation.status == "ACTIVE")
    return [reservation_out(r, batch_no) for r, batch_no in db.execute(query.order_by(StockReservation.id.desc()).limit(500))]


@router.post("/inventory/reservations", response_model=ReservationOut, status_code=status.HTTP_201_CREATED,
             summary="Reserve stock for a known clinical need (reduces usable stock)")
def create_reservation(
    body: ReservationCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(INVENTORY_WRITE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    batch = db.get(InventoryBatch, body.batch_id)
    if batch is None:
        raise NotFoundError(f"Batch {body.batch_id} not found.")
    ensure_facility_scope(current, batch.facility_id, "reserve stock")

    def operation():
        reservation = inventory_ledger.create_reservation(
            db, batch_id=body.batch_id, quantity=body.quantity, reason=body.reason, user_id=current.id,
        )
        run_forecasts(db, user_id=current.id, trigger=f"RESERVATION:{reservation.id}")
        return reservation_out(reservation, batch.batch_no)

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /inventory/reservations",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


@router.post("/inventory/reservations/{reservation_id}/release", response_model=ReservationOut)
def release_reservation(
    reservation_id: int,
    body: ReasonRequest,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(INVENTORY_WRITE))],
) -> ReservationOut:
    reservation = db.get(StockReservation, reservation_id)
    if reservation is None:
        raise NotFoundError(f"Reservation {reservation_id} not found.")
    ensure_facility_scope(current, reservation.facility_id, "release reservations")
    reservation = inventory_ledger.release_reservation(db, reservation_id=reservation_id, user_id=current.id, reason=body.reason)
    run_forecasts(db, user_id=current.id, trigger=f"RESERVATION_RELEASED:{reservation.id}")
    db.commit()
    batch = db.get(InventoryBatch, reservation.batch_id)
    return reservation_out(reservation, batch.batch_no)


# --- Consumption ----------------------------------------------------------------------------------


@router.get("/consumption", response_model=Page[ConsumptionOut])
def list_consumption(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[ConsumptionOut]:
    query = select(ConsumptionRecord)
    if facility_id is not None:
        query = query.where(ConsumptionRecord.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(ConsumptionRecord.medicine_id == medicine_id)
    if date_from is not None:
        query = query.where(ConsumptionRecord.date >= date_from)
    if date_to is not None:
        query = query.where(ConsumptionRecord.date <= date_to)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(ConsumptionRecord.date.desc(), ConsumptionRecord.id.desc()).limit(paging.limit).offset(paging.offset))
    return Page(items=[ConsumptionOut.model_validate(r) for r in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/consumption/trend", summary="Daily consumption for one series; missing days are null, never zero")
def consumption_trend(
    db: DbSession, _: AuthUser, facility_id: int, medicine_id: int, days: Annotated[int, Query(ge=7, le=365)] = 90
) -> dict[str, Any]:
    points = consumption_series(db, facility_id, medicine_id, days)
    observed = [p["quantity"] for p in points if p["quantity"] is not None]
    return {
        "facility_id": facility_id,
        "medicine_id": medicine_id,
        "points": points,
        "observed_days": len(observed),
        "missing_days": len(points) - len(observed),
        "mean": round(sum(observed) / len(observed), 3) if observed else None,
    }


def _record(db, current: CurrentUser, entry: ConsumptionCreate) -> dict:
    ensure_facility_scope(current, entry.facility_id, "record consumption")
    day = entry.date or get_simulation_date(db)
    result = inventory_ledger.record_consumption(
        db, facility_id=entry.facility_id, medicine_id=entry.medicine_id, quantity=entry.quantity, day=day, user_id=current.id,
    )
    return {
        "record_id": result["record_id"],
        "facility_id": entry.facility_id,
        "medicine_id": entry.medicine_id,
        "date": day.isoformat(),
        "quantity": entry.quantity,
        "daily_total": result["daily_total"],
        "batches": [{"batch_id": m.batch_id, "quantity": -m.quantity, "balance_after": m.balance_after} for m in result["movements"]],
    }


@router.post("/consumption", status_code=status.HTTP_201_CREATED,
             summary="Record dispensed quantity (FEFO deduction) and return the recalculated risk")
def record_consumption(
    body: ConsumptionCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(CONSUMPTION_WRITE))],
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    def operation() -> dict:
        before = latest_series(db, facility_id=body.facility_id, medicine_id=body.medicine_id)[0]
        recorded = _record(db, current, body)
        run = run_forecasts(db, user_id=current.id, trigger=f"CONSUMPTION:{body.facility_id}:{body.medicine_id}")
        return {
            **recorded,
            "series_before": before[0] if before else None,
            "series_after": _series_row(db, body.facility_id, body.medicine_id, run.id),
            "forecast_run_id": run.id,
        }

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /consumption",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


@router.post("/consumption/bulk", status_code=status.HTTP_201_CREATED, summary="Record many entries atomically")
def record_consumption_bulk(
    body: ConsumptionBulkCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(CONSUMPTION_WRITE))],
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    def operation() -> dict:
        recorded = [_record(db, current, entry) for entry in body.entries]
        run = run_forecasts(db, user_id=current.id, trigger=f"CONSUMPTION_BULK:{len(recorded)}")
        return {"recorded": recorded, "count": len(recorded), "forecast_run_id": run.id}

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /consumption/bulk",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result
