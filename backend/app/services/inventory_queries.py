"""Read models for inventory and stockout views.

A *series* is one facility × medicine on the formulary; its id is the stock policy id. Series rows come from
the latest forecast snapshot (refreshed after every stock-changing operation), so list views never
recompute forecasts.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import (
    ConsumptionRecord,
    ForecastRun,
    ForecastSnapshot,
    InventoryBatch,
    PurchaseOrder,
    PurchaseOrderItem,
    StockMovement,
    StockPolicy,
    StockReservation,
    TransferProposal,
)
from app.models.enums import OPEN_PO_STATUSES, RISK_ORDER, ReservationStatus, RiskLevel, TransferStatus
from app.services.analytics import _names, ensure_forecast_run, snapshot_row
from app.services.settings_service import get_simulation_date

SORTS = {
    "risk": lambda r: (RISK_ORDER[RiskLevel(r["risk_level"])], r["days_until_stockout"] if r["days_until_stockout"] is not None else 10**6, r["facility_code"], r["medicine_name"]),
    "days": lambda r: (r["days_until_stockout"] if r["days_until_stockout"] is not None else 10**6, r["facility_code"]),
    "facility": lambda r: (r["facility_code"], r["medicine_name"]),
    "medicine": lambda r: (r["medicine_name"], r["facility_code"]),
    "cover": lambda r: (r["days_of_cover"] if r["days_of_cover"] is not None else 10**6, r["facility_code"]),
}


def latest_series(
    db: Session,
    *,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    risk: list[RiskLevel] | None = None,
    confidence: str | None = None,
    q: str | None = None,
    below_safety_stock: bool | None = None,
    sort: str = "risk",
) -> tuple[list[dict], ForecastRun]:
    run = ensure_forecast_run(db)
    facilities, medicines = _names(db)
    query = select(ForecastSnapshot).where(ForecastSnapshot.run_id == run.id)
    if facility_id is not None:
        query = query.where(ForecastSnapshot.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(ForecastSnapshot.medicine_id == medicine_id)
    if risk:
        query = query.where(ForecastSnapshot.risk_level.in_(risk))
    policies = {(p.facility_id, p.medicine_id): p.id for p in db.scalars(select(StockPolicy))}
    rows = []
    needle = (q or "").strip().lower()
    for snapshot in db.scalars(query):
        row = snapshot_row(snapshot, facilities, medicines)
        if confidence and row["confidence"] != confidence:
            continue
        if below_safety_stock is not None and row["below_safety_stock"] != below_safety_stock:
            continue
        if needle and needle not in row["medicine_name"].lower() and needle not in row["facility_name"].lower() \
                and needle not in medicines[snapshot.medicine_id].code.lower():
            continue
        row["series_id"] = policies.get((snapshot.facility_id, snapshot.medicine_id))
        rows.append(row)
    rows.sort(key=SORTS.get(sort, SORTS["risk"]))
    return rows, run


def risk_history(db: Session, facility_id: int, medicine_id: int, limit: int = 30) -> list[dict]:
    rows = db.execute(
        select(ForecastSnapshot, ForecastRun.created_at, ForecastRun.trigger)
        .join(ForecastRun, ForecastRun.id == ForecastSnapshot.run_id)
        .where(ForecastSnapshot.facility_id == facility_id, ForecastSnapshot.medicine_id == medicine_id)
        .order_by(ForecastSnapshot.run_id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "run_id": s.run_id,
            "created_at": created_at.isoformat(),
            "trigger": trigger,
            "risk_level": s.risk_level.value,
            "days_until_stockout": s.days_until_stockout,
            "usable_stock": s.usable_stock,
            "forecast_daily_demand": round(s.forecast_daily_demand, 3),
            "confidence": s.confidence.value,
        }
        for s, created_at, trigger in reversed(rows)
    ]


def consumption_series(db: Session, facility_id: int, medicine_id: int, days: int = 90) -> list[dict]:
    """Daily consumption with explicit gaps (quantity null) — missing days are never shown as zero."""
    as_of = get_simulation_date(db)
    start = as_of - timedelta(days=days)
    recorded = dict(
        db.execute(
            select(ConsumptionRecord.date, ConsumptionRecord.quantity).where(
                ConsumptionRecord.facility_id == facility_id,
                ConsumptionRecord.medicine_id == medicine_id,
                ConsumptionRecord.date > start,
                ConsumptionRecord.date <= as_of,
            )
        ).all()
    )
    return [
        {"date": (start + timedelta(days=i)).isoformat(), "quantity": recorded.get(start + timedelta(days=i))}
        for i in range(1, days + 1)
    ]


def snapshot_detail(db: Session, snapshot: ForecastSnapshot) -> dict:
    facilities, medicines = _names(db)
    row = snapshot_row(snapshot, facilities, medicines)
    policy = db.scalar(
        select(StockPolicy).where(StockPolicy.facility_id == snapshot.facility_id, StockPolicy.medicine_id == snapshot.medicine_id)
    )
    return {
        **row,
        "series_id": policy.id if policy else None,
        "run_id": snapshot.run_id,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "data_quality": snapshot.data_quality,
        "calculation": snapshot.calculation,
        "history": risk_history(db, snapshot.facility_id, snapshot.medicine_id),
    }


def series_detail(db: Session, policy_id: int) -> dict:
    policy = db.get(StockPolicy, policy_id)
    if policy is None:
        raise NotFoundError(f"Inventory series {policy_id} not found.")
    run = ensure_forecast_run(db)
    snapshot = db.scalar(
        select(ForecastSnapshot).where(
            ForecastSnapshot.run_id == run.id,
            ForecastSnapshot.facility_id == policy.facility_id,
            ForecastSnapshot.medicine_id == policy.medicine_id,
        )
    )
    if snapshot is None:
        raise NotFoundError("No forecast snapshot for this series; run the forecasting engine.")
    as_of = get_simulation_date(db)
    batches = list(
        db.scalars(
            select(InventoryBatch)
            .where(InventoryBatch.facility_id == policy.facility_id, InventoryBatch.medicine_id == policy.medicine_id)
            .order_by(InventoryBatch.expiry_date, InventoryBatch.id)
        )
    )
    movements = list(
        db.scalars(
            select(StockMovement)
            .where(StockMovement.facility_id == policy.facility_id, StockMovement.medicine_id == policy.medicine_id)
            .order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc())
            .limit(25)
        )
    )
    reservations = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.facility_id == policy.facility_id,
                StockReservation.medicine_id == policy.medicine_id,
                StockReservation.status == ReservationStatus.ACTIVE,
            )
        )
    )
    open_orders = db.execute(
        select(PurchaseOrder.id, PurchaseOrder.po_number, PurchaseOrder.status, PurchaseOrder.expected_date, PurchaseOrderItem.quantity, PurchaseOrderItem.received_quantity)
        .join(PurchaseOrderItem, PurchaseOrderItem.order_id == PurchaseOrder.id)
        .where(
            PurchaseOrder.facility_id == policy.facility_id,
            PurchaseOrderItem.medicine_id == policy.medicine_id,
            PurchaseOrder.status.in_(OPEN_PO_STATUSES),
        )
    ).all()
    transfers = list(
        db.scalars(
            select(TransferProposal)
            .where(
                TransferProposal.medicine_id == policy.medicine_id,
                (TransferProposal.source_facility_id == policy.facility_id)
                | (TransferProposal.destination_facility_id == policy.facility_id),
            )
            .order_by(TransferProposal.id.desc())
            .limit(10)
        )
    )
    return {
        "series_id": policy.id,
        "as_of": as_of.isoformat(),
        "snapshot": snapshot_detail(db, snapshot),
        "policy": {
            "safety_stock": policy.safety_stock,
            "review_period_days": policy.review_period_days,
            "supplier_id": policy.supplier_id,
            "supplier_name": policy.supplier.name,
            "lead_time_days": policy.supplier.lead_time_days,
        },
        "batches": batches,
        "movements": movements,
        "reservations": reservations,
        "open_orders": [
            {
                "order_id": order_id, "po_number": po_number, "status": status.value, "expected_date": expected.isoformat(),
                "quantity": quantity, "received_quantity": received, "overdue": expected < as_of,
            }
            for order_id, po_number, status, expected, quantity, received in open_orders
        ],
        "transfers": transfers,
        "consumption": consumption_series(db, policy.facility_id, policy.medicine_id),
        "in_transit": [t.id for t in transfers if t.status == TransferStatus.APPROVED],
    }
