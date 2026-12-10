"""ORM → API schema conversion (kept out of routers so every endpoint renders entities the same way)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.engine.params import ExpiryThresholds
from app.engine.risk import classify_expiry
from app.models import (
    AuditLog,
    DecisionBrief,
    Facility,
    InventoryBatch,
    PurchaseOrder,
    Recommendation,
    SimulationScenario,
    StockMovement,
    StockReservation,
    TransferProposal,
    User,
)
from app.models.enums import OPEN_PO_STATUSES, TransferMode
from app.schemas.common import MedicineRef, Ref
from app.schemas.identity import AuditLogOut, UserOut
from app.schemas.inventory import BatchOut, MovementOut, ReservationOut
from app.schemas.workflow import (
    BriefOut,
    OrderItemOut,
    OrderOut,
    ProposalOut,
    RecommendationOut,
    ScenarioOut,
    TransferItemOut,
)
from app.services.inventory_ledger import active_reserved


def user_out(user: User, permissions: Iterable[str] = ()) -> UserOut:
    facility_name = None
    if user.facility_id is not None:
        session = Session.object_session(user)
        facility = session.get(Facility, user.facility_id) if session else None
        facility_name = facility.name if facility else None
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        role_code=user.role.code,
        role_name=user.role.name,
        facility_id=user.facility_id,
        facility_name=facility_name,
        is_active=user.is_active,
        last_login_at=user.last_login_at,
        permissions=sorted(permissions),
    )


def batches_out(db: Session, batches: list[InventoryBatch], as_of: date, thresholds: ExpiryThresholds) -> list[BatchOut]:
    reserved = active_reserved(db, [b.id for b in batches])
    rows = []
    for batch in batches:
        days = (batch.expiry_date - as_of).days
        held = reserved.get(batch.id, 0)
        rows.append(
            BatchOut(
                id=batch.id,
                facility_id=batch.facility_id,
                facility_name=batch.facility.name,
                medicine_id=batch.medicine_id,
                medicine_name=batch.medicine.display_name,
                unit=batch.medicine.unit,
                batch_no=batch.batch_no,
                manufacturing_date=batch.manufacturing_date,
                expiry_date=batch.expiry_date,
                days_to_expiry=days,
                expiry_status=classify_expiry(days, thresholds),
                quantity=batch.quantity,
                reserved=held,
                usable=0 if days <= 0 else max(0, batch.quantity - held),
                unit_cost=float(batch.unit_cost),
                received_date=batch.received_date,
                storage_location=batch.storage_location,
                source_batch_id=batch.source_batch_id,
                version=batch.version,
            )
        )
    return rows


def movements_out(db: Session, movements: list[StockMovement]) -> list[MovementOut]:
    user_ids = {m.performed_by for m in movements if m.performed_by is not None}
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).all()) if user_ids else {}
    return [
        MovementOut(
            id=m.id,
            batch_id=m.batch_id,
            batch_no=m.batch.batch_no,
            facility_id=m.facility_id,
            facility_name=m.batch.facility.name,
            medicine_id=m.medicine_id,
            medicine_name=m.batch.medicine.display_name,
            movement_type=m.movement_type,
            quantity=m.quantity,
            balance_after=m.balance_after,
            business_date=m.business_date,
            reference_type=m.reference_type,
            reference_id=m.reference_id,
            reason=m.reason,
            performed_by=m.performed_by,
            performed_by_name=names.get(m.performed_by),
            occurred_at=m.occurred_at,
        )
        for m in movements
    ]


def reservation_out(reservation: StockReservation, batch_no: str) -> ReservationOut:
    return ReservationOut(
        id=reservation.id,
        batch_id=reservation.batch_id,
        batch_no=batch_no,
        facility_id=reservation.facility_id,
        medicine_id=reservation.medicine_id,
        quantity=reservation.quantity,
        kind=reservation.kind,
        status=reservation.status,
        reference_type=reservation.reference_type,
        reference_id=reservation.reference_id,
        reason=reservation.reason,
        created_by=reservation.created_by,
        created_at=reservation.created_at,
        resolved_at=reservation.resolved_at,
    )


def recommendation_out(rec: Recommendation, *, detail: bool = False) -> RecommendationOut:
    mode = (rec.evidence or {}).get("mode")
    return RecommendationOut(
        id=rec.id,
        run_id=rec.run_id,
        type=rec.type,
        priority=rec.priority,
        status=rec.status,
        facility=Ref(id=rec.facility.id, name=rec.facility.name),
        source_facility=Ref(id=rec.source_facility.id, name=rec.source_facility.name) if rec.source_facility else None,
        medicine=MedicineRef(id=rec.medicine.id, name=rec.medicine.display_name, unit=rec.medicine.unit),
        quantity=rec.quantity,
        score=rec.score,
        title=rec.title,
        explanation=rec.explanation,
        mode=TransferMode(mode) if mode else None,
        created_at=rec.created_at,
        resolved_at=rec.resolved_at,
        resolved_by=rec.resolved_by,
        evidence=rec.evidence if detail else None,
    )


def _proposal_actors(proposal: TransferProposal) -> dict[str, str]:
    """Display names of the people who acted on a proposal (id → name), for the lifecycle view."""
    ids = {proposal.created_by, proposal.approved_by, proposal.rejected_by, proposal.completed_by, proposal.cancelled_by} - {None}
    session = object_session(proposal)
    if not ids or session is None:
        return {}
    return {str(user_id): name for user_id, name in session.execute(select(User.id, User.name).where(User.id.in_(ids)))}


def proposal_out(proposal: TransferProposal, *, detail: bool = False) -> ProposalOut:
    return ProposalOut(
        id=proposal.id,
        proposal_no=proposal.proposal_no,
        recommendation_id=proposal.recommendation_id,
        source_facility=Ref(id=proposal.source_facility.id, name=proposal.source_facility.name),
        destination_facility=Ref(id=proposal.destination_facility.id, name=proposal.destination_facility.name),
        medicine=MedicineRef(id=proposal.medicine.id, name=proposal.medicine.display_name, unit=proposal.medicine.unit),
        mode=proposal.mode,
        status=proposal.status,
        quantity=proposal.quantity,
        legality_mode=proposal.legality_mode,
        transit_days=proposal.transit_days,
        transport_cost=float(proposal.transport_cost),
        expected_arrival_date=proposal.expected_arrival_date,
        notes=proposal.notes,
        created_by=proposal.created_by,
        created_at=proposal.created_at,
        approved_by=proposal.approved_by,
        approved_at=proposal.approved_at,
        rejected_by=proposal.rejected_by,
        rejected_at=proposal.rejected_at,
        rejection_reason=proposal.rejection_reason,
        completed_by=proposal.completed_by,
        completed_at=proposal.completed_at,
        cancelled_by=proposal.cancelled_by,
        cancelled_at=proposal.cancelled_at,
        version=proposal.version,
        items=[
            TransferItemOut(
                id=item.id,
                batch_id=item.batch_id,
                batch_no=item.batch.batch_no,
                expiry_date=item.batch.expiry_date,
                quantity=item.quantity,
                destination_batch_id=item.destination_batch_id,
            )
            for item in proposal.items
        ],
        evidence=proposal.evidence if detail else None,
        approval_validation=proposal.approval_validation if detail else None,
        outcome=proposal.outcome if detail else None,
        actors=_proposal_actors(proposal) if detail else {},
    )


def order_out(order: PurchaseOrder, as_of: date) -> OrderOut:
    items = [
        OrderItemOut(
            id=item.id,
            medicine_id=item.medicine_id,
            medicine_name=item.medicine.display_name,
            unit=item.medicine.unit,
            quantity=item.quantity,
            received_quantity=item.received_quantity,
            unit_cost=float(item.unit_cost),
        )
        for item in order.items
    ]
    return OrderOut(
        id=order.id,
        po_number=order.po_number,
        facility=Ref(id=order.facility.id, name=order.facility.name),
        supplier=Ref(id=order.supplier.id, name=order.supplier.name),
        status=order.status,
        order_date=order.order_date,
        expected_date=order.expected_date,
        received_date=order.received_date,
        overdue=order.status in OPEN_PO_STATUSES and order.expected_date < as_of,
        recommendation_id=order.recommendation_id,
        notes=order.notes,
        created_by=order.created_by,
        created_at=order.created_at,
        version=order.version,
        total_value=round(sum(i.quantity * i.unit_cost for i in items), 2),
        items=items,
    )


def brief_out(brief: DecisionBrief, *, detail: bool = False) -> BriefOut:
    return BriefOut(
        id=brief.id,
        facility=Ref(id=brief.facility.id, name=brief.facility.name),
        medicine=MedicineRef(id=brief.medicine.id, name=brief.medicine.display_name, unit=brief.medicine.unit),
        recommendation_id=brief.recommendation_id,
        forecast_run_id=brief.forecast_run_id,
        generator=brief.generator,
        model=brief.model,
        confidence=brief.confidence,
        headline=brief.headline,
        created_by=brief.created_by,
        created_at=brief.created_at,
        content=brief.content if detail else None,
        structured_input=brief.structured_input if detail else None,
    )


def scenario_out(scenario: SimulationScenario, *, detail: bool = False) -> ScenarioOut:
    return ScenarioOut(
        id=scenario.id,
        name=scenario.name,
        description=scenario.description,
        facility=Ref(id=scenario.facility.id, name=scenario.facility.name),
        medicine=MedicineRef(id=scenario.medicine.id, name=scenario.medicine.display_name, unit=scenario.medicine.unit),
        donor_facility=Ref(id=scenario.donor_facility.id, name=scenario.donor_facility.name) if scenario.donor_facility else None,
        parameters=scenario.parameters or {},
        is_preset=scenario.is_preset,
        created_by=scenario.created_by,
        created_at=scenario.created_at,
        last_run_at=scenario.last_run_at,
        best_scenario=(scenario.last_result or {}).get("best_scenario"),
        last_result=scenario.last_result if detail else None,
    )


def audit_out(log: AuditLog, user_name: str | None) -> AuditLogOut:
    return AuditLogOut(
        id=log.id,
        user_id=log.user_id,
        user_name=user_name,
        action=log.action,
        entity_type=log.entity_type,
        entity_id=log.entity_id,
        details=log.details or {},
        created_at=log.created_at,
    )
