"""Expiry intelligence service (Module B): batch-level wastage exposure and eligible recipients."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.engine.expiry import BatchExpiryAssessment, assess_network_expiry, assess_series_expiry
from app.engine.network import NetworkState
from app.engine.redistribution import recipients_for_batch
from app.models import ForecastRun, InventoryBatch
from app.models.enums import ExpiryRisk
from app.services.forecasting import run_forecasts
from app.services.state_loader import attach_latest_demand, load_network_state

EXPIRY_ORDER = {ExpiryRisk.EXPIRED: 0, ExpiryRisk.CRITICAL: 1, ExpiryRisk.HIGH: 2, ExpiryRisk.MEDIUM: 3, ExpiryRisk.NORMAL: 4}


def load_state_with_demand(db: Session, *, medicine_ids: set[int] | None = None) -> tuple[NetworkState, ForecastRun]:
    """Network state using demand from the latest stored forecast (running one if none exists)."""
    state = load_network_state(db, include_history=False, medicine_ids=medicine_ids)
    run = attach_latest_demand(db, state)
    if run is None:
        run_forecasts(db, user_id=None, trigger="AUTO_INITIAL")
        db.commit()
        run = attach_latest_demand(db, state)
    return state, run


def network_expiry(db: Session) -> tuple[list[BatchExpiryAssessment], NetworkState, ForecastRun]:
    state, run = load_state_with_demand(db)
    return assess_network_expiry(state), state, run


def overview(db: Session) -> dict:
    assessments, state, run = network_expiry(db)
    by_status: dict[str, dict] = {
        status.value: {"batches": 0, "units": 0, "potential_wastage_units": 0.0, "value_at_risk": 0.0}
        for status in ExpiryRisk
    }
    by_facility: dict[int, dict] = defaultdict(lambda: {"batches_at_risk": 0, "potential_wastage_units": 0.0, "value_at_risk": 0.0})
    for a in assessments:
        bucket = by_status[a.status.value]
        bucket["batches"] += 1
        bucket["units"] += a.quantity
        bucket["potential_wastage_units"] += a.potential_surplus
        bucket["value_at_risk"] += a.value_at_risk
        if a.potential_surplus > 0.5:
            facility = by_facility[a.facility_id]
            facility["batches_at_risk"] += 1
            facility["potential_wastage_units"] += a.potential_surplus
            facility["value_at_risk"] += a.value_at_risk
    for bucket in by_status.values():
        bucket["potential_wastage_units"] = round(bucket["potential_wastage_units"], 1)
        bucket["value_at_risk"] = round(bucket["value_at_risk"], 2)
    facilities = [
        {
            "facility_id": facility_id,
            "facility_name": state.facilities[facility_id].name,
            "batches_at_risk": values["batches_at_risk"],
            "potential_wastage_units": round(values["potential_wastage_units"], 1),
            "value_at_risk": round(values["value_at_risk"], 2),
        }
        for facility_id, values in sorted(by_facility.items(), key=lambda item: -item[1]["value_at_risk"])
    ]
    near_expiry = [a for a in assessments if a.status in (ExpiryRisk.CRITICAL, ExpiryRisk.HIGH, ExpiryRisk.MEDIUM)]
    return {
        "as_of": state.as_of.isoformat(),
        "forecast_run_id": run.id,
        "total_batches": len(assessments),
        "near_expiry_batches": len(near_expiry),
        "expired_batches": by_status[ExpiryRisk.EXPIRED.value]["batches"],
        "units_approaching_expiry": sum(a.quantity for a in near_expiry),
        "potential_wastage_units": round(sum(a.potential_surplus for a in assessments if a.status != ExpiryRisk.EXPIRED), 1),
        "potential_wastage_value": round(sum(a.value_at_risk for a in assessments if a.status != ExpiryRisk.EXPIRED), 2),
        "expired_value": round(sum(a.value_at_risk for a in assessments if a.status == ExpiryRisk.EXPIRED), 2),
        "by_status": by_status,
        "by_facility": facilities,
        "thresholds": state.params.expiry.model_dump(),
    }


def at_risk(db: Session, *, include_normal: bool = False, facility_id: int | None = None) -> tuple[list[BatchExpiryAssessment], NetworkState]:
    assessments, state, _ = network_expiry(db)
    selected = [
        a
        for a in assessments
        if (include_normal or a.status != ExpiryRisk.NORMAL or a.potential_surplus > 0.5)
        and (facility_id is None or a.facility_id == facility_id)
    ]
    selected.sort(key=lambda a: (EXPIRY_ORDER[a.status], -a.value_at_risk, a.days_to_expiry))
    return selected, state


def batch_detail(db: Session, batch_id: int) -> dict:
    batch = db.get(InventoryBatch, batch_id)
    if batch is None:
        raise NotFoundError(f"Batch {batch_id} not found.")
    state, run = load_state_with_demand(db, medicine_ids={batch.medicine_id})
    key = (batch.facility_id, batch.medicine_id)
    if key not in state.series:
        raise NotFoundError("Batch belongs to a medicine outside the facility formulary.")
    assessments = {a.batch_id: a for a in assess_series_expiry(state, key)}
    assessment = assessments.get(batch_id)
    if assessment is None:
        raise NotFoundError("Batch has no remaining stock.")
    recipients = []
    if assessment.potential_surplus > 0.5 and assessment.status != ExpiryRisk.EXPIRED:
        for candidate in recipients_for_batch(state, key, batch_id):
            recipients.append(
                {
                    "facility_id": candidate.recipient_id,
                    "facility_name": state.facilities[candidate.recipient_id].name,
                    "feasible": candidate.feasible,
                    "absorbable_quantity": candidate.components.get("expiry_safe") if candidate.components else 0,
                    "proposed_quantity": candidate.quantity if candidate.feasible else 0,
                    "transit_days": candidate.transport.transit_days if candidate.transport else None,
                    "transport_cost": round(candidate.transport.cost, 2) if candidate.transport else None,
                    "wastage_avoided_units": (
                        round(candidate.donor_impact["projected_wastage_before"] - candidate.donor_impact["projected_wastage_after"], 1)
                        if candidate.donor_impact
                        else 0
                    ),
                    "reasons": candidate.rejection_reasons,
                }
            )
    return {
        "assessment": assessment.to_dict(),
        "facility_name": state.facilities[batch.facility_id].name,
        "medicine_name": state.medicines[batch.medicine_id].name,
        "unit": state.medicines[batch.medicine_id].unit,
        "siblings": [a.to_dict() for a in sorted(assessments.values(), key=lambda a: (a.expiry_date, a.batch_id))],
        "eligible_recipients": recipients,
        "forecast_run_id": run.id,
        "method_note": (
            "Expected consumption allocates forecast demand First-Expiry-First-Out across this facility's batches "
            "and inbound supply. Recipients must consume the stock before (expiry − handling buffer), after transit."
        ),
    }
