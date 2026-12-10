"""Redistribution service (Module C): engine runs → recommendations → proposals → approval → completion.

A recommendation never moves stock. A proposal moves stock only after authorised approval (which
reserves the donor batches) and an explicit completion (which writes TRANSFER_OUT / TRANSFER_IN ledger
entries). Every transition re-validates constraints against the current state under row locks.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleViolation, ConflictError, NotFoundError, PermissionDenied
from app.engine.network import NetworkState
from app.engine.params import EngineParameters
from app.engine.redistribution import RecipientPlan, RedistributionContext, TransferCandidate, evaluate_transfer, plan_network
from app.engine.risk import classify_expiry
from app.models import (
    Recommendation,
    RecommendationRun,
    StockReservation,
    TransferItem,
    TransferProposal,
    User,
)
from app.models.enums import (
    EngineName,
    MovementType,
    Priority,
    RecommendationStatus,
    RecommendationType,
    ReservationKind,
    ReservationStatus,
    RiskLevel,
    RoleCode,
    TransferMode,
    TransferStatus,
)
from app.services.audit import record_audit
from app.services.expiry_engine import load_state_with_demand
from app.services.forecasting import run_forecasts
from app.services.inventory_ledger import apply_movement, create_reservation, lock_batch, receive_batch
from app.services.settings_service import get_engine_parameters, get_simulation_date


def _now() -> datetime:
    return datetime.now(UTC)


def _priority(plan: RecipientPlan, candidate: TransferCandidate, state: NetworkState) -> Priority:
    if plan.mode == TransferMode.SHORTAGE:
        return {RiskLevel.CRITICAL: Priority.CRITICAL, RiskLevel.HIGH: Priority.HIGH}.get(plan.risk, Priority.MEDIUM)
    soonest = min((a.expiry_date for a in candidate.allocations), default=None)
    if soonest is None:
        return Priority.LOW
    status = classify_expiry((soonest - state.as_of).days, state.params.expiry)
    return Priority.HIGH if status.value in ("CRITICAL", "HIGH") else Priority.MEDIUM


def _explain(candidate: TransferCandidate, state: NetworkState) -> tuple[str, str]:
    medicine = state.medicines[candidate.medicine_id]
    donor = state.facilities[candidate.donor_id].name
    recipient = state.facilities[candidate.recipient_id].name
    c = candidate.components
    title = f"Transfer {candidate.quantity} {medicine.unit} of {medicine.name}: {donor} → {recipient}"
    before = candidate.recipient_impact["before"]
    after = candidate.recipient_impact["after"]
    waste_avoided = candidate.donor_impact["projected_wastage_before"] - candidate.donor_impact["projected_wastage_after"]
    if candidate.mode == TransferMode.SHORTAGE:
        situation = (
            f"{recipient} is projected to stock out in {before['days_until_stockout']} day(s) ({before['risk']})."
            if before["days_until_stockout"] is not None
            else f"{recipient} is below its target cover ({before['risk']})."
        )
    else:
        situation = f"{donor} is projected to waste {candidate.donor_impact['projected_wastage_before']:.0f} {medicine.unit} at expiry."
    explanation = (
        f"{situation} {donor} can release up to {c['donor_surplus']} while keeping its safety stock for "
        f"{c['donor_protection_days']} days. Quantity = min(donor surplus {c['donor_surplus']}, "
        f"{c['need_basis'].lower()} {c['recipient_need']}, expiry-safe {c['expiry_safe']}, cap {c['logistics_cap']}) = "
        f"{candidate.quantity} (binding: {candidate.binding_constraint.replace('_', ' ')}). After transfer: {recipient} "
        f"risk {before['risk']} → {after['risk']}"
        + (f"; network expiry wastage −{waste_avoided:.0f} {medicine.unit}." if waste_avoided >= 1 else ".")
    )
    return title, explanation


def _named_summary(candidate: TransferCandidate, state: NetworkState, *, role: str) -> dict:
    summary = candidate.summary()
    facility_id = candidate.donor_id if role == "donor" else candidate.recipient_id
    summary["facility_id"] = facility_id
    summary["facility_name"] = state.facilities[facility_id].name
    return summary


def run_redistribution(db: Session, *, user_id: int | None) -> RecommendationRun:
    started = time.perf_counter()
    state, forecast_run = load_state_with_demand(db)
    plan = plan_network(state)

    db.execute(
        update(Recommendation)
        .where(Recommendation.type == RecommendationType.TRANSFER, Recommendation.status == RecommendationStatus.OPEN)
        .values(status=RecommendationStatus.SUPERSEDED, resolved_at=_now())
    )
    run = RecommendationRun(
        engine=EngineName.REDISTRIBUTION,
        as_of_date=state.as_of,
        forecast_run_id=forecast_run.id,
        parameters={"transfer": state.params.transfer.model_dump(), "risk": state.params.risk.model_dump()},
        summary={},
        duration_ms=0,
        triggered_by=user_id,
    )
    db.add(run)
    db.flush()

    created = 0
    units = 0
    waste_avoided = 0.0
    value_protected = 0.0
    unresolved = []
    by_mode = {TransferMode.SHORTAGE.value: 0, TransferMode.WASTAGE_PREVENTION.value: 0}
    for item in plan.plans:
        if not item.selected:
            if item.mode == TransferMode.SHORTAGE:
                reasons = sorted({reason for c in item.rejected for reason in c.rejection_reasons})
                unresolved.append(
                    {
                        "facility_id": item.recipient_key[0],
                        "facility_name": state.facilities[item.recipient_key[0]].name,
                        "medicine_id": item.recipient_key[1],
                        "medicine_name": state.medicines[item.recipient_key[1]].name,
                        "risk": item.risk.value,
                        "days_until_stockout": item.days_until_stockout,
                        "donors_evaluated": len(item.rejected),
                        "reasons": reasons[:4],
                    }
                )
            continue
        for rank, candidate in enumerate(item.selected):
            title, explanation = _explain(candidate, state)
            medicine = state.medicines[candidate.medicine_id]
            avoided = candidate.donor_impact["projected_wastage_before"] - candidate.donor_impact["projected_wastage_after"]
            evidence = {
                "mode": candidate.mode.value,
                "candidate": candidate.to_dict(),
                "rank_within_recipient": rank + 1,
                "alternatives": [_named_summary(c, state, role="donor" if item.mode == TransferMode.SHORTAGE else "recipient") for c in item.alternatives],
                "rejected": [_named_summary(c, state, role="donor" if item.mode == TransferMode.SHORTAGE else "recipient") for c in item.rejected],
                "recipient": {
                    "facility_id": candidate.recipient_id,
                    "facility_name": state.facilities[candidate.recipient_id].name,
                    "risk": item.risk.value if item.mode == TransferMode.SHORTAGE else candidate.recipient_impact["before"]["risk"],
                    "days_until_stockout": candidate.recipient_impact["before"]["days_until_stockout"],
                },
                "donor": {"facility_id": candidate.donor_id, "facility_name": state.facilities[candidate.donor_id].name},
                "medicine": {"id": medicine.id, "name": medicine.name, "unit": medicine.unit, "unit_cost": medicine.unit_cost},
                "provenance": {"forecast_run_id": forecast_run.id, "recommendation_run_id": run.id, "as_of": state.as_of.isoformat()},
            }
            db.add(
                Recommendation(
                    run_id=run.id,
                    type=RecommendationType.TRANSFER,
                    priority=_priority(item, candidate, state),
                    status=RecommendationStatus.OPEN,
                    facility_id=candidate.recipient_id,
                    medicine_id=candidate.medicine_id,
                    source_facility_id=candidate.donor_id,
                    quantity=candidate.quantity,
                    score=candidate.objective["improvement"],
                    title=title,
                    explanation=explanation,
                    evidence=evidence,
                )
            )
            created += 1
            units += candidate.quantity
            waste_avoided += max(0.0, avoided)
            value_protected += candidate.objective["improvement"]
            by_mode[candidate.mode.value] += 1

    run.summary = {
        "recommendations": created,
        "by_mode": by_mode,
        "units_proposed": units,
        "wastage_avoided_units": round(waste_avoided, 1),
        "objective_improvement": round(value_protected, 2),
        "pairs_evaluated": plan.pairs_evaluated,
        "recipients_considered": plan.recipients_considered,
        "unresolved_shortages": unresolved,
    }
    run.duration_ms = int((time.perf_counter() - started) * 1000)
    record_audit(
        db, user_id=user_id, action="REDISTRIBUTION_RUN", entity_type="recommendation_run", entity_id=run.id,
        details={k: v for k, v in run.summary.items() if k != "unresolved_shortages"},
    )
    return run


# --- Proposal workflow ------------------------------------------------------------------------


def _is_admin(user: User) -> bool:
    return user.role.code == RoleCode.ADMIN


def _check_scope(user: User, proposal: TransferProposal, *, action: str) -> None:
    """Facility-scoped staff act only on transfers involving their facility (approval: donor side only)."""
    if _is_admin(user) or user.facility_id is None:
        return
    if action == "approve" and user.facility_id != proposal.source_facility_id:
        raise PermissionDenied("Only the donor facility's manager or an administrator can approve this transfer.")
    if user.facility_id not in (proposal.source_facility_id, proposal.destination_facility_id):
        raise PermissionDenied("You can only act on transfers involving your facility.")


def _lock_proposal(db: Session, proposal_id: int) -> TransferProposal:
    proposal = db.scalar(select(TransferProposal).where(TransferProposal.id == proposal_id).with_for_update(of=TransferProposal))
    if proposal is None:
        raise NotFoundError(f"Transfer proposal {proposal_id} not found.")
    return proposal


def _evaluate_now(
    db: Session,
    *,
    recipient_id: int,
    donor_id: int,
    medicine_id: int,
    mode: TransferMode,
    requested_quantity: int | None = None,
    batch_filter: set[int] | None = None,
    fixed_allocations: dict[int, int] | None = None,
) -> tuple[TransferCandidate, NetworkState, int]:
    state, forecast_run = load_state_with_demand(db, medicine_ids={medicine_id})
    for facility_id in (recipient_id, donor_id):
        if (facility_id, medicine_id) not in state.series:
            raise BusinessRuleViolation(f"{state.facilities.get(facility_id).name if facility_id in state.facilities else facility_id} does not stock this medicine.")
    ctx = RedistributionContext(state)
    candidate = evaluate_transfer(
        ctx, (recipient_id, medicine_id), (donor_id, medicine_id), mode,
        requested_quantity=requested_quantity, batch_filter=batch_filter, fixed_allocations=fixed_allocations,
    )
    return candidate, state, forecast_run.id


def _failed_checks(candidate: TransferCandidate) -> list[dict]:
    return [
        {"code": check.code, "label": check.label, "detail": check.detail}
        for check in candidate.checks
        if not check.passed
    ]


def create_proposal(
    db: Session,
    *,
    user: User,
    recommendation_id: int | None = None,
    source_facility_id: int | None = None,
    destination_facility_id: int | None = None,
    medicine_id: int | None = None,
    quantity: int | None = None,
    notes: str = "",
    mode: TransferMode | None = None,
    batch_id: int | None = None,
) -> TransferProposal:
    recommendation = None
    batch_filter = None
    if recommendation_id is not None:
        recommendation = db.scalar(select(Recommendation).where(Recommendation.id == recommendation_id).with_for_update(of=Recommendation))
        if recommendation is None or recommendation.type != RecommendationType.TRANSFER:
            raise NotFoundError(f"Transfer recommendation {recommendation_id} not found.")
        if recommendation.status != RecommendationStatus.OPEN:
            raise ConflictError(f"Recommendation is {recommendation.status.value.lower()}; a proposal cannot be created from it.")
        mode = TransferMode(recommendation.evidence["mode"])
        source_facility_id = recommendation.source_facility_id
        destination_facility_id = recommendation.facility_id
        medicine_id = recommendation.medicine_id
        if mode == TransferMode.WASTAGE_PREVENTION:
            batch_filter = {a["batch_id"] for a in recommendation.evidence["candidate"]["allocations"]}
    else:
        if None in (source_facility_id, destination_facility_id, medicine_id, quantity):
            raise BusinessRuleViolation("Manual proposals need source, destination, medicine and quantity.")
        mode = mode or TransferMode.SHORTAGE
        if batch_id is not None:
            batch_filter = {batch_id}

    if not _is_admin(user) and user.facility_id is not None and user.facility_id not in (source_facility_id, destination_facility_id):
        raise PermissionDenied("You can only propose transfers involving your facility.")

    candidate, state, forecast_run_id = _evaluate_now(
        db, recipient_id=destination_facility_id, donor_id=source_facility_id, medicine_id=medicine_id, mode=mode,
        requested_quantity=quantity, batch_filter=batch_filter,
    )
    if not candidate.feasible:
        raise BusinessRuleViolation(
            "The transfer does not satisfy all constraints with current stock.",
            {"failed_checks": _failed_checks(candidate), "reasons": candidate.rejection_reasons},
        )

    proposal = TransferProposal(
        proposal_no=f"PENDING-{uuid.uuid4().hex[:12]}",
        recommendation_id=recommendation.id if recommendation else None,
        source_facility_id=source_facility_id,
        destination_facility_id=destination_facility_id,
        medicine_id=medicine_id,
        mode=mode,
        status=TransferStatus.PENDING_APPROVAL,
        quantity=candidate.quantity,
        legality_mode=candidate.legality.mode if candidate.legality else None,
        transit_days=candidate.transport.transit_days,
        transport_cost=Decimal(str(round(candidate.transport.cost, 2))),
        evidence={
            **candidate.to_dict(),
            "validated_as_of": state.as_of.isoformat(),
            "forecast_run_id": forecast_run_id,
            "recommended_quantity": recommendation.quantity if recommendation else None,
        },
        notes=notes,
        created_by=user.id,
    )
    for allocation in candidate.allocations:
        proposal.items.append(TransferItem(batch_id=allocation.batch_id, quantity=allocation.quantity))
    db.add(proposal)
    db.flush()
    proposal.proposal_no = f"TR-{state.as_of.year}-{proposal.id:04d}"
    if recommendation is not None:
        recommendation.status = RecommendationStatus.ACCEPTED
        recommendation.resolved_at = _now()
        recommendation.resolved_by = user.id
    record_audit(
        db, user_id=user.id, action="TRANSFER_PROPOSED", entity_type="transfer_proposal", entity_id=proposal.id,
        details={"proposal_no": proposal.proposal_no, "quantity": proposal.quantity, "recommendation_id": recommendation_id,
                 "source_facility_id": source_facility_id, "destination_facility_id": destination_facility_id},
    )
    return proposal


def approve_proposal(db: Session, *, user: User, proposal_id: int) -> TransferProposal:
    params: EngineParameters = get_engine_parameters(db)
    proposal = _lock_proposal(db, proposal_id)
    if proposal.status != TransferStatus.PENDING_APPROVAL:
        raise ConflictError(
            f"Proposal {proposal.proposal_no} is {proposal.status.value.lower().replace('_', ' ')}; only pending proposals can be approved."
        )
    _check_scope(user, proposal, action="approve")
    if params.governance.require_separate_approver and proposal.created_by == user.id:
        raise PermissionDenied("Governance requires a different person to approve a proposal than the one who created it.")

    for item in proposal.items:
        lock_batch(db, item.batch_id)
    candidate, state, forecast_run_id = _evaluate_now(
        db, recipient_id=proposal.destination_facility_id, donor_id=proposal.source_facility_id,
        medicine_id=proposal.medicine_id, mode=proposal.mode,
        fixed_allocations={item.batch_id: item.quantity for item in proposal.items},
    )
    if not candidate.feasible:
        raise BusinessRuleViolation(
            "Approval blocked: the transfer no longer satisfies all constraints with current stock.",
            {"failed_checks": _failed_checks(candidate), "reasons": candidate.rejection_reasons},
        )
    for item in proposal.items:
        create_reservation(
            db, batch_id=item.batch_id, quantity=item.quantity, reason=f"Committed to transfer {proposal.proposal_no}",
            user_id=user.id, kind=ReservationKind.TRANSFER_COMMITMENT, reference_type="transfer_proposal", reference_id=str(proposal.id),
        )
    proposal.status = TransferStatus.APPROVED
    proposal.approved_by = user.id
    proposal.approved_at = _now()
    proposal.expected_arrival_date = state.as_of + timedelta(days=proposal.transit_days)
    proposal.approval_validation = {**candidate.to_dict(), "validated_as_of": state.as_of.isoformat(), "forecast_run_id": forecast_run_id}
    db.flush()
    record_audit(
        db, user_id=user.id, action="TRANSFER_APPROVED", entity_type="transfer_proposal", entity_id=proposal.id,
        details={"proposal_no": proposal.proposal_no, "quantity": proposal.quantity,
                 "checks_passed": [c.code for c in candidate.checks if c.passed]},
    )
    run_forecasts(db, user_id=user.id, trigger=f"TRANSFER_APPROVED:{proposal.proposal_no}")
    return proposal


def reject_proposal(db: Session, *, user: User, proposal_id: int, reason: str) -> TransferProposal:
    if not reason.strip():
        raise BusinessRuleViolation("A rejection reason is required.")
    proposal = _lock_proposal(db, proposal_id)
    if proposal.status != TransferStatus.PENDING_APPROVAL:
        raise ConflictError(f"Proposal {proposal.proposal_no} is {proposal.status.value.lower()}; only pending proposals can be rejected.")
    _check_scope(user, proposal, action="approve")
    proposal.status = TransferStatus.REJECTED
    proposal.rejected_by = user.id
    proposal.rejected_at = _now()
    proposal.rejection_reason = reason
    db.flush()
    record_audit(db, user_id=user.id, action="TRANSFER_REJECTED", entity_type="transfer_proposal", entity_id=proposal.id,
                 details={"proposal_no": proposal.proposal_no, "reason": reason})
    return proposal


def cancel_proposal(db: Session, *, user: User, proposal_id: int, reason: str) -> TransferProposal:
    proposal = _lock_proposal(db, proposal_id)
    if proposal.status not in (TransferStatus.PENDING_APPROVAL, TransferStatus.APPROVED):
        raise ConflictError(f"Proposal {proposal.proposal_no} is {proposal.status.value.lower()} and cannot be cancelled.")
    _check_scope(user, proposal, action="cancel")
    released = _set_reservations(db, proposal, ReservationStatus.RELEASED)
    proposal.status = TransferStatus.CANCELLED
    proposal.cancelled_by = user.id
    proposal.cancelled_at = _now()
    proposal.notes = (proposal.notes + f" Cancelled: {reason}").strip()
    db.flush()
    record_audit(db, user_id=user.id, action="TRANSFER_CANCELLED", entity_type="transfer_proposal", entity_id=proposal.id,
                 details={"proposal_no": proposal.proposal_no, "reason": reason, "reservations_released": released})
    if released:
        run_forecasts(db, user_id=user.id, trigger=f"TRANSFER_CANCELLED:{proposal.proposal_no}")
    return proposal


def _set_reservations(db: Session, proposal: TransferProposal, status: ReservationStatus) -> int:
    reservations = list(
        db.scalars(
            select(StockReservation)
            .where(
                StockReservation.reference_type == "transfer_proposal",
                StockReservation.reference_id == str(proposal.id),
                StockReservation.status == ReservationStatus.ACTIVE,
            )
            .with_for_update(of=StockReservation)
        )
    )
    for reservation in reservations:
        reservation.status = status
        reservation.resolved_at = _now()
    return len(reservations)


def _series_snapshot(db: Session, facility_id: int, medicine_id: int) -> dict:
    """Live stockout metrics for one series from the current ledger (closed-loop evaluation)."""
    from app.engine.projection import project_inventory
    from app.engine.risk import classify_stockout_risk

    state, _ = load_state_with_demand(db, medicine_ids={medicine_id})
    key = (facility_id, medicine_id)
    series = state.series[key]
    demand = state.demand_for(key)
    projection = project_inventory(
        series.lots(state.as_of, state.params.forecast.assumed_shelf_life_days_for_inbound), demand, state.as_of,
        state.params.forecast.projection_horizon_days,
    )
    return {
        "usable_stock": series.usable(state.as_of),
        "physical_stock": series.physical(state.as_of),
        "daily_demand": round(demand, 3),
        "days_until_stockout": projection.stockout_day,
        "stockout_date": projection.stockout_date.isoformat() if projection.stockout_date else None,
        "cover_days": round(projection.cover_days, 2) if projection.cover_days is not None else None,
        "risk": classify_stockout_risk(projection.stockout_day, state.params.risk).value,
        "safety_stock": series.safety_stock,
        "unmet_demand_30d": round(projection.unmet_between(0, 30), 2),
    }


def complete_proposal(db: Session, *, user: User, proposal_id: int) -> TransferProposal:
    proposal = _lock_proposal(db, proposal_id)
    if proposal.status != TransferStatus.APPROVED:
        raise ConflictError(
            f"Proposal {proposal.proposal_no} is {proposal.status.value.lower().replace('_', ' ')}; only approved transfers can be completed."
        )
    _check_scope(user, proposal, action="complete")
    as_of = get_simulation_date(db)
    movements = []
    for item in proposal.items:
        donor_batch = lock_batch(db, item.batch_id)
        if donor_batch.quantity < item.quantity:
            raise ConflictError(f"Batch {donor_batch.batch_no} holds {donor_batch.quantity} units; {item.quantity} required.")
        out = apply_movement(
            db, donor_batch, movement_type=MovementType.TRANSFER_OUT, quantity=-item.quantity, business_date=as_of,
            user_id=user.id, reason=f"Transfer {proposal.proposal_no} dispatched", reference_type="transfer_proposal",
            reference_id=str(proposal.id),
        )
        destination_batch, incoming = receive_batch(
            db, facility_id=proposal.destination_facility_id, medicine_id=proposal.medicine_id,
            batch_no=donor_batch.batch_no, manufacturing_date=donor_batch.manufacturing_date,
            expiry_date=donor_batch.expiry_date, quantity=item.quantity, unit_cost=donor_batch.unit_cost, user_id=user.id,
            movement_type=MovementType.TRANSFER_IN, reason=f"Transfer {proposal.proposal_no} received",
            reference_type="transfer_proposal", reference_id=str(proposal.id), source_batch_id=donor_batch.id,
        )
        item.destination_batch_id = destination_batch.id
        movements.append((out, incoming))
    _set_reservations(db, proposal, ReservationStatus.FULFILLED)
    proposal.status = TransferStatus.COMPLETED
    proposal.completed_by = user.id
    proposal.completed_at = _now()
    db.flush()

    after_recipient = _series_snapshot(db, proposal.destination_facility_id, proposal.medicine_id)
    after_donor = _series_snapshot(db, proposal.source_facility_id, proposal.medicine_id)
    predicted = proposal.approval_validation or proposal.evidence
    proposal.outcome = {
        "recipient": {"before": predicted["recipient_impact"]["before"], "after_completion": after_recipient},
        "donor": {"before": predicted["donor_impact"]["before"], "after_completion": after_donor},
        "predicted_after": {"recipient": predicted["recipient_impact"]["after"], "donor": predicted["donor_impact"]["after"]},
        "ledger": [
            {"batch_id": out.batch_id, "out_movement_id": out.id, "in_movement_id": incoming.id, "in_batch_id": incoming.batch_id,
             "quantity": incoming.quantity}
            for out, incoming in movements
        ],
        "recalculated_as_of": as_of.isoformat(),
    }
    record_audit(
        db, user_id=user.id, action="TRANSFER_COMPLETED", entity_type="transfer_proposal", entity_id=proposal.id,
        details={"proposal_no": proposal.proposal_no, "quantity": proposal.quantity,
                 "recipient_risk_after": after_recipient["risk"], "donor_risk_after": after_donor["risk"]},
    )
    run_forecasts(db, user_id=user.id, trigger=f"TRANSFER_COMPLETED:{proposal.proposal_no}")
    return proposal
