"""Read-only aggregates for the dashboard and analytics views.

Every figure is derived from stored engine outputs (forecast snapshots, recommendation runs), the stock
ledger and workflow tables. Nothing here estimates or invents values.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    ForecastRun,
    ForecastSnapshot,
    Medicine,
    PurchaseOrder,
    PurchaseOrderItem,
    Recommendation,
    StockMovement,
    TransferProposal,
    User,
)
from app.models.enums import (
    OPEN_PO_STATUSES,
    RISK_ORDER,
    MovementType,
    RecommendationStatus,
    RecommendationType,
    RiskLevel,
    TransferStatus,
)
from app.services import expiry_engine
from app.services.forecasting import run_forecasts
from app.services.settings_service import get_simulation_date
from app.services.state_loader import latest_forecast_run


def ensure_forecast_run(db: Session) -> ForecastRun:
    run = latest_forecast_run(db)
    if run is None:
        run = run_forecasts(db, user_id=None, trigger="AUTO_INITIAL")
        db.commit()
    return run


def _names(db: Session) -> tuple[dict[int, Facility], dict[int, Medicine]]:
    facilities = {f.id: f for f in db.scalars(select(Facility))}
    medicines = {m.id: m for m in db.scalars(select(Medicine))}
    return facilities, medicines


def snapshot_row(snapshot: ForecastSnapshot, facilities: dict[int, Facility], medicines: dict[int, Medicine]) -> dict:
    facility = facilities[snapshot.facility_id]
    medicine = medicines[snapshot.medicine_id]
    calculation = snapshot.calculation or {}
    return {
        "snapshot_id": snapshot.id,
        "facility_id": facility.id,
        "facility_name": facility.name,
        "facility_code": facility.code,
        "medicine_id": medicine.id,
        "medicine_name": medicine.display_name,
        "unit": medicine.unit,
        "is_essential": medicine.is_essential,
        "risk_level": snapshot.risk_level.value,
        "days_until_stockout": snapshot.days_until_stockout,
        "projected_stockout_date": snapshot.projected_stockout_date.isoformat() if snapshot.projected_stockout_date else None,
        "days_of_cover": round(snapshot.days_of_cover, 2) if snapshot.days_of_cover is not None else None,
        "forecast_daily_demand": round(snapshot.forecast_daily_demand, 3),
        "usable_stock": snapshot.usable_stock,
        "physical_stock": snapshot.physical_stock,
        "reserved_stock": snapshot.reserved_stock,
        "safety_stock": snapshot.safety_stock,
        "below_safety_stock": calculation.get("below_safety_stock", snapshot.usable_stock < snapshot.safety_stock),
        "method": snapshot.method,
        "confidence": snapshot.confidence.value,
        "flag_codes": [flag["code"] for flag in (snapshot.data_quality or {}).get("flags", [])],
        "recommended_action": calculation.get("recommended_action"),
    }


# Sign-ins are access events, not decisions: they stay in the audit log but not in the dashboard feed.
ACTIVITY_EXCLUDED_ACTIONS = ("LOGIN", "LOGIN_FAILED")


def _activity(db: Session, limit: int = 12) -> list[dict]:
    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(AuditLog.action.notin_(ACTIVITY_EXCLUDED_ACTIONS))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    return [
        {
            "id": log.id,
            "action": log.action,
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
            "user_name": user_name or "System",
            "created_at": log.created_at.isoformat(),
            "details": log.details,
        }
        for log, user_name in rows
    ]


def dashboard(db: Session) -> dict:
    run = ensure_forecast_run(db)
    facilities, medicines = _names(db)
    snapshots = list(db.scalars(select(ForecastSnapshot).where(ForecastSnapshot.run_id == run.id)))
    rows = [snapshot_row(s, facilities, medicines) for s in snapshots]

    at_risk = sorted(
        (r for r in rows if r["risk_level"] in (RiskLevel.CRITICAL.value, RiskLevel.HIGH.value)),
        key=lambda r: (RISK_ORDER[RiskLevel(r["risk_level"])], r["days_until_stockout"] if r["days_until_stockout"] is not None else 999, not r["is_essential"]),
    )

    expiry = expiry_engine.overview(db)
    expiry_by_facility = {item["facility_id"]: item for item in expiry["by_facility"]}

    by_facility: dict[int, dict] = {}
    for facility in sorted(facilities.values(), key=lambda f: f.code):
        counts = Counter(r["risk_level"] for r in rows if r["facility_id"] == facility.id)
        exp = expiry_by_facility.get(facility.id, {})
        by_facility[facility.id] = {
            "facility_id": facility.id,
            "facility_code": facility.code,
            "facility_name": facility.name,
            "type": facility.type.value,
            "region": facility.region,
            "latitude": facility.latitude,
            "longitude": facility.longitude,
            "has_cold_chain": facility.has_cold_chain,
            "series": sum(counts.values()),
            "risk_counts": {level.value: counts.get(level.value, 0) for level in RiskLevel},
            "below_safety_stock": sum(1 for r in rows if r["facility_id"] == facility.id and r["below_safety_stock"]),
            "expiry_value_at_risk": exp.get("value_at_risk", 0.0),
            "expiry_units_at_risk": exp.get("potential_wastage_units", 0.0),
        }

    open_recs = db.execute(
        select(Recommendation.type, func.count(), func.coalesce(func.sum(Recommendation.quantity), 0))
        .where(Recommendation.status == RecommendationStatus.OPEN)
        .group_by(Recommendation.type)
    ).all()
    open_by_type = {rec_type.value: {"count": count, "units": int(units)} for rec_type, count, units in open_recs}
    procurement_value = db.scalar(
        select(func.coalesce(func.sum(Recommendation.quantity * Medicine.unit_cost), 0))
        .join(Medicine, Medicine.id == Recommendation.medicine_id)
        .where(Recommendation.status == RecommendationStatus.OPEN, Recommendation.type == RecommendationType.PROCUREMENT)
    )
    transfer_status = dict(
        db.execute(select(TransferProposal.status, func.count()).group_by(TransferProposal.status)).all()
    )
    open_pos = db.execute(
        select(func.count(func.distinct(PurchaseOrder.id)), func.coalesce(func.sum(PurchaseOrderItem.quantity * PurchaseOrderItem.unit_cost), 0))
        .join(PurchaseOrderItem, PurchaseOrderItem.order_id == PurchaseOrder.id)
        .where(PurchaseOrder.status.in_(OPEN_PO_STATUSES))
    ).one()
    summary = run.summary or {}
    backtest = summary.get("backtest", {})
    production = next((m for m in backtest.get("methods", []) if m["method"] == backtest.get("production_method")), None)

    return {
        "as_of": get_simulation_date(db).isoformat(),
        "simulated_data": True,
        "forecast_run": {
            "id": run.id,
            "created_at": run.created_at.isoformat(),
            "trigger": run.trigger,
            "model_version": run.model_version,
            "series_count": run.series_count,
            "duration_ms": run.duration_ms,
        },
        "kpis": {
            "facilities": len(facilities),
            "medicines": len(medicines),
            "series": len(rows),
            "risk_counts": {level.value: sum(1 for r in rows if r["risk_level"] == level.value) for level in RiskLevel},
            "below_safety_stock": sum(1 for r in rows if r["below_safety_stock"]),
            "unmet_demand_30d_units": summary.get("unmet_demand_30d_units"),
            "series_with_quality_issues": summary.get("series_with_quality_issues"),
            "expiry_value_at_risk": expiry["potential_wastage_value"],
            "expiry_units_at_risk": expiry["potential_wastage_units"],
            "near_expiry_batches": expiry["near_expiry_batches"],
            "expired_batches": expiry["expired_batches"],
            "open_transfer_recommendations": open_by_type.get(RecommendationType.TRANSFER.value, {"count": 0, "units": 0}),
            "open_procurement_recommendations": {
                **open_by_type.get(RecommendationType.PROCUREMENT.value, {"count": 0, "units": 0}),
                "estimated_value": round(float(procurement_value or 0), 2),
            },
            "transfers_pending_approval": transfer_status.get(TransferStatus.PENDING_APPROVAL, 0),
            "transfers_in_transit": transfer_status.get(TransferStatus.APPROVED, 0),
            "transfers_completed": transfer_status.get(TransferStatus.COMPLETED, 0),
            "open_purchase_orders": {"count": open_pos[0], "value": round(float(open_pos[1]), 2)},
            "forecast_wape": production["wape"] if production else None,
            "confidence_counts": summary.get("confidence_counts", {}),
        },
        "at_risk": at_risk[:15],
        "facilities": list(by_facility.values()),
        "activity": _activity(db),
    }


def analytics(db: Session, *, runs: int = 20) -> dict:
    ensure_forecast_run(db)
    facilities, medicines = _names(db)
    as_of = get_simulation_date(db)

    run_rows = list(db.scalars(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(runs)))
    risk_trend = [
        {
            "run_id": r.id,
            "created_at": r.created_at.isoformat(),
            "trigger": r.trigger,
            "risk_counts": (r.summary or {}).get("risk_counts", {}),
            "unmet_demand_30d_units": (r.summary or {}).get("unmet_demand_30d_units"),
            "below_safety_stock": (r.summary or {}).get("below_safety_stock"),
        }
        for r in reversed(run_rows)
    ]
    latest = run_rows[0] if run_rows else None

    # Network consumption per day over the recorded history, total and by therapeutic class.
    start = as_of - timedelta(days=90)
    daily = db.execute(
        select(ConsumptionRecord.date, func.sum(ConsumptionRecord.quantity))
        .where(ConsumptionRecord.date >= start, ConsumptionRecord.date <= as_of)
        .group_by(ConsumptionRecord.date)
        .order_by(ConsumptionRecord.date)
    ).all()
    by_class_rows = db.execute(
        select(Medicine.therapeutic_class, func.sum(ConsumptionRecord.quantity), func.sum(ConsumptionRecord.quantity * Medicine.unit_cost))
        .join(Medicine, Medicine.id == ConsumptionRecord.medicine_id)
        .where(ConsumptionRecord.date > as_of - timedelta(days=30), ConsumptionRecord.date <= as_of)
        .group_by(Medicine.therapeutic_class)
    ).all()
    by_class = sorted(
        ({"therapeutic_class": c, "units_30d": int(u), "value_30d": round(float(v), 2)} for c, u, v in by_class_rows),
        key=lambda item: -item["value_30d"],
    )

    expiry = expiry_engine.overview(db)
    written_off = db.execute(
        select(func.count(), func.coalesce(func.sum(-StockMovement.quantity), 0))
        .where(StockMovement.movement_type == MovementType.EXPIRY_WRITE_OFF)
    ).one()

    proposals = list(db.scalars(select(TransferProposal)))
    status_counts = Counter(p.status.value for p in proposals)
    mode_counts = Counter(p.mode.value for p in proposals)
    completed = [p for p in proposals if p.status == TransferStatus.COMPLETED]
    approved_or_done = [p for p in proposals if p.status in (TransferStatus.APPROVED, TransferStatus.COMPLETED)]

    def wastage_avoided(p: TransferProposal) -> float:
        objective = (p.approval_validation or p.evidence or {}).get("objective") or {}
        units = objective.get("W_wastage_units") or {}
        return max(0.0, float(units.get("before", 0.0)) - float(units.get("after", 0.0)))

    def unmet_avoided(p: TransferProposal) -> float:
        objective = (p.approval_validation or p.evidence or {}).get("objective") or {}
        units = objective.get("U_unmet_units") or {}
        return max(0.0, float(units.get("before", 0.0)) - float(units.get("after", 0.0)))

    pos = list(db.scalars(select(PurchaseOrder)))
    po_status: dict[str, dict] = defaultdict(lambda: {"count": 0, "units": 0, "value": 0.0})
    for order in pos:
        bucket = po_status[order.status.value]
        bucket["count"] += 1
        for item in order.items:
            bucket["units"] += item.quantity
            bucket["value"] += float(item.unit_cost) * item.quantity
    for bucket in po_status.values():
        bucket["value"] = round(bucket["value"], 2)
    overdue_pos = sum(1 for o in pos if o.status in OPEN_PO_STATUSES and o.expected_date < as_of)

    rec_priority = db.execute(
        select(Recommendation.type, Recommendation.priority, func.count())
        .where(Recommendation.status == RecommendationStatus.OPEN)
        .group_by(Recommendation.type, Recommendation.priority)
    ).all()

    # Facility × risk matrix from the latest snapshot set.
    matrix = []
    if latest is not None:
        snapshot_counts = db.execute(
            select(ForecastSnapshot.facility_id, ForecastSnapshot.risk_level, func.count())
            .where(ForecastSnapshot.run_id == latest.id)
            .group_by(ForecastSnapshot.facility_id, ForecastSnapshot.risk_level)
        ).all()
        grid: dict[int, dict] = defaultdict(lambda: {level.value: 0 for level in RiskLevel})
        for facility_id, level, count in snapshot_counts:
            grid[facility_id][level.value] = count
        matrix = [
            {"facility_id": f.id, "facility_name": f.name, "facility_code": f.code, **grid[f.id]}
            for f in sorted(facilities.values(), key=lambda f: f.code)
        ]

    return {
        "as_of": as_of.isoformat(),
        "simulated_data": True,
        "risk_trend": risk_trend,
        "risk_matrix": matrix,
        "consumption": {
            "daily": [{"date": d.isoformat(), "units": int(u)} for d, u in daily],
            "by_therapeutic_class_30d": by_class,
        },
        "expiry": {
            "by_status": expiry["by_status"],
            "by_facility": expiry["by_facility"],
            "potential_wastage_value": expiry["potential_wastage_value"],
            "expired_value": expiry["expired_value"],
            "written_off": {"movements": written_off[0], "units": int(written_off[1])},
        },
        "transfers": {
            "by_status": dict(status_counts),
            "by_mode": dict(mode_counts),
            "units_moved": sum(p.quantity for p in completed),
            "units_committed": sum(p.quantity for p in approved_or_done),
            "transport_cost": round(sum(float(p.transport_cost) for p in approved_or_done), 2),
            "predicted_wastage_avoided_units": round(sum(wastage_avoided(p) for p in approved_or_done), 1),
            "predicted_unmet_demand_avoided_units": round(sum(unmet_avoided(p) for p in approved_or_done), 1),
        },
        "procurement": {
            "orders_by_status": dict(po_status),
            "overdue_open_orders": overdue_pos,
            "open_recommendations": [
                {"type": t.value, "priority": p.value, "count": c} for t, p, c in rec_priority
            ],
        },
        "forecast_accuracy": (latest.summary or {}).get("backtest") if latest else None,
        "data_quality": {
            "series_with_quality_issues": (latest.summary or {}).get("series_with_quality_issues") if latest else None,
            "confidence_counts": (latest.summary or {}).get("confidence_counts") if latest else None,
        },
    }
