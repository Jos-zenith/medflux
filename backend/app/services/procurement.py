"""Procurement service (Module D): recommendations and purchase-order lifecycle."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.engine.procurement import assess_procurement
from app.models import (
    Medicine,
    PurchaseOrder,
    PurchaseOrderItem,
    Recommendation,
    RecommendationRun,
    StockPolicy,
    Supplier,
    User,
)
from app.models.enums import (
    OPEN_PO_STATUSES,
    EngineName,
    PurchaseOrderStatus,
    RecommendationStatus,
    RecommendationType,
)
from app.services.audit import record_audit
from app.services.expiry_engine import load_state_with_demand
from app.services.forecasting import run_forecasts
from app.services.inventory_ledger import receive_batch
from app.services.settings_service import get_engine_parameters, get_simulation_date

ALLOWED_TRANSITIONS = {
    PurchaseOrderStatus.DRAFT: {PurchaseOrderStatus.SUBMITTED, PurchaseOrderStatus.CANCELLED},
    PurchaseOrderStatus.SUBMITTED: {PurchaseOrderStatus.CONFIRMED, PurchaseOrderStatus.RECEIVED, PurchaseOrderStatus.CANCELLED},
    PurchaseOrderStatus.CONFIRMED: {PurchaseOrderStatus.RECEIVED, PurchaseOrderStatus.CANCELLED},
    PurchaseOrderStatus.RECEIVED: set(),
    PurchaseOrderStatus.CANCELLED: set(),
}


def run_procurement(db: Session, *, user_id: int | None) -> RecommendationRun:
    started = time.perf_counter()
    state, forecast_run = load_state_with_demand(db)

    # Redistribution first: open transfer recommendations offset the order quantity they could cover.
    offsets: dict[tuple[int, int], tuple[int, dict]] = {}
    for rec in db.scalars(
        select(Recommendation).where(
            Recommendation.type == RecommendationType.TRANSFER, Recommendation.status == RecommendationStatus.OPEN
        )
    ):
        key = (rec.facility_id, rec.medicine_id)
        quantity, reference = offsets.get(key, (0, {"recommendation_ids": [], "donors": []}))
        reference["recommendation_ids"].append(rec.id)
        reference["donors"].append(rec.source_facility.name if rec.source_facility else None)
        offsets[key] = (quantity + rec.quantity, reference)

    db.execute(
        update(Recommendation)
        .where(Recommendation.type == RecommendationType.PROCUREMENT, Recommendation.status == RecommendationStatus.OPEN)
        .values(status=RecommendationStatus.SUPERSEDED, resolved_at=datetime.now(UTC))
    )
    run = RecommendationRun(
        engine=EngineName.PROCUREMENT,
        as_of_date=state.as_of,
        forecast_run_id=forecast_run.id,
        parameters={"note": "Lead time and review period per stock policy and supplier."},
        summary={},
        duration_ms=0,
        triggered_by=user_id,
    )
    db.add(run)
    db.flush()

    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0}
    total_units = 0
    total_value = 0.0
    suppressed = []
    offset_units = 0
    for key in sorted(state.series):
        offset, reference = offsets.get(key, (0, None))
        assessment = assess_procurement(state, key, redistribution_offset=offset, redistribution_reference=reference)
        medicine = state.medicines[key[1]]
        facility = state.facilities[key[0]]
        if assessment.recommended_quantity == 0:
            if assessment.suppressed_by_inbound:
                suppressed.append(
                    {
                        "facility_id": key[0],
                        "facility_name": facility.name,
                        "medicine_id": key[1],
                        "medicine_name": medicine.name,
                        "covered_by": [o["reference"] for o in assessment.open_orders],
                        "requirement_without_orders": round(assessment.raw_requirement + assessment.confirmed_inbound_po, 1),
                    }
                )
            continue
        counts[assessment.priority.value] += 1
        total_units += assessment.recommended_quantity
        total_value += assessment.recommended_quantity * medicine.unit_cost
        offset_units += assessment.redistribution_offset
        db.add(
            Recommendation(
                run_id=run.id,
                type=RecommendationType.PROCUREMENT,
                priority=assessment.priority,
                status=RecommendationStatus.OPEN,
                facility_id=key[0],
                medicine_id=key[1],
                quantity=assessment.recommended_quantity,
                score=None,
                title=f"Order {assessment.recommended_quantity} {medicine.unit} of {medicine.name} for {facility.name}",
                explanation=assessment.explanation(medicine.unit),
                evidence={
                    "calculation": assessment.calculation(),
                    "supplier": {"id": assessment.supplier_id, "name": assessment.supplier_name, "lead_time_days": assessment.lead_time_days},
                    "medicine": {"id": medicine.id, "name": medicine.name, "unit": medicine.unit, "unit_cost": medicine.unit_cost},
                    "facility": {"id": facility.id, "name": facility.name},
                    "estimated_value": round(assessment.recommended_quantity * medicine.unit_cost, 2),
                    "net_order_if_transfer_approved": assessment.net_after_transfer,
                    "provenance": {"forecast_run_id": forecast_run.id, "recommendation_run_id": run.id, "as_of": state.as_of.isoformat()},
                },
            )
        )
    run.summary = {
        "recommendations": sum(counts.values()),
        "by_priority": counts,
        "total_units": total_units,
        "estimated_value": round(total_value, 2),
        "units_coverable_by_redistribution": offset_units,
        "suppressed_by_open_orders": suppressed,
    }
    run.duration_ms = int((time.perf_counter() - started) * 1000)
    record_audit(
        db, user_id=user_id, action="PROCUREMENT_RUN", entity_type="recommendation_run", entity_id=run.id,
        details={k: v for k, v in run.summary.items() if k != "suppressed_by_open_orders"},
    )
    return run


def create_purchase_order(
    db: Session,
    *,
    user: User,
    recommendation_id: int | None,
    facility_id: int | None,
    supplier_id: int | None,
    items: list[tuple[int, int]],
    notes: str = "",
    submit: bool = True,
) -> PurchaseOrder:
    as_of = get_simulation_date(db)
    recommendation = None
    if recommendation_id is not None:
        recommendation = db.scalar(select(Recommendation).where(Recommendation.id == recommendation_id).with_for_update(of=Recommendation))
        if recommendation is None or recommendation.type != RecommendationType.PROCUREMENT:
            raise NotFoundError(f"Procurement recommendation {recommendation_id} not found.")
        if recommendation.status != RecommendationStatus.OPEN:
            raise ConflictError(
                f"Recommendation is {recommendation.status.value.lower()}: an order already exists or it was superseded."
            )
        facility_id = recommendation.facility_id
        if not items:
            items = [(recommendation.medicine_id, recommendation.quantity)]
        if any(medicine_id != recommendation.medicine_id for medicine_id, _ in items):
            raise BusinessRuleViolation("An order created from a recommendation must be for the recommended medicine.")
    if facility_id is None or not items:
        raise BusinessRuleViolation("A purchase order needs a facility and at least one item.")

    policies = {
        p.medicine_id: p
        for p in db.scalars(select(StockPolicy).where(StockPolicy.facility_id == facility_id, StockPolicy.medicine_id.in_([m for m, _ in items])))
    }
    for medicine_id, quantity in items:
        if quantity <= 0:
            raise BusinessRuleViolation("Order quantities must be positive.")
        if medicine_id not in policies:
            raise BusinessRuleViolation(f"Medicine {medicine_id} is not on this facility's formulary.")
    supplier_id = supplier_id or policies[items[0][0]].supplier_id
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise NotFoundError(f"Supplier {supplier_id} not found.")

    order = PurchaseOrder(
        po_number=f"PENDING-{uuid.uuid4().hex[:12]}",
        facility_id=facility_id,
        supplier_id=supplier.id,
        status=PurchaseOrderStatus.SUBMITTED if submit else PurchaseOrderStatus.DRAFT,
        order_date=as_of,
        expected_date=as_of + timedelta(days=supplier.lead_time_days),
        recommendation_id=recommendation.id if recommendation else None,
        notes=notes,
        created_by=user.id,
    )
    medicines = {m.id: m for m in db.scalars(select(Medicine).where(Medicine.id.in_([m for m, _ in items])))}
    for medicine_id, quantity in items:
        order.items.append(PurchaseOrderItem(medicine_id=medicine_id, quantity=quantity, unit_cost=medicines[medicine_id].unit_cost))
    db.add(order)
    db.flush()
    order.po_number = f"PO-{as_of.year}-{order.id:04d}"
    if recommendation is not None:
        recommendation.status = RecommendationStatus.ACCEPTED
        recommendation.resolved_at = datetime.now(UTC)
        recommendation.resolved_by = user.id
    record_audit(
        db, user_id=user.id, action="PURCHASE_ORDER_CREATED", entity_type="purchase_order", entity_id=order.id,
        details={"po_number": order.po_number, "recommendation_id": recommendation_id, "status": order.status.value,
                 "items": [{"medicine_id": m, "quantity": q} for m, q in items]},
    )
    if order.status in OPEN_PO_STATUSES:
        run_forecasts(db, user_id=user.id, trigger=f"PO_CREATED:{order.po_number}")
    return order


def update_purchase_order(
    db: Session,
    *,
    user: User,
    order_id: int,
    status: PurchaseOrderStatus,
    expected_date: date | None = None,
    receipts: dict[int, dict] | None = None,
) -> PurchaseOrder:
    order = db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == order_id).with_for_update(of=PurchaseOrder))
    if order is None:
        raise NotFoundError(f"Purchase order {order_id} not found.")
    previous = order.status
    if status != previous and status not in ALLOWED_TRANSITIONS[previous]:
        raise ConflictError(f"Cannot change a {previous.value.lower()} order to {status.value.lower()}.")
    if expected_date is not None:
        if previous not in (PurchaseOrderStatus.DRAFT, *OPEN_PO_STATUSES):
            raise ConflictError("Only open orders can be rescheduled.")
        order.expected_date = expected_date

    received_batches = []
    if status == PurchaseOrderStatus.RECEIVED and previous != PurchaseOrderStatus.RECEIVED:
        as_of = get_simulation_date(db)
        shelf_life = get_engine_parameters(db).forecast.assumed_shelf_life_days_for_inbound
        for item in order.items:
            details = (receipts or {}).get(item.id, {})
            outstanding = item.quantity - item.received_quantity
            quantity = int(details.get("quantity", outstanding))
            if quantity <= 0 or quantity > outstanding:
                raise BusinessRuleViolation(f"Received quantity for item {item.id} must be between 1 and {outstanding}.")
            batch, movement = receive_batch(
                db, facility_id=order.facility_id, medicine_id=item.medicine_id,
                batch_no=details.get("batch_no") or f"{order.po_number}-{item.id}",
                manufacturing_date=details.get("manufacturing_date") or (as_of - timedelta(days=30)),
                expiry_date=details.get("expiry_date") or (as_of + timedelta(days=shelf_life)),
                quantity=quantity, unit_cost=item.unit_cost, user_id=user.id, reason=f"Received against {order.po_number}",
                reference_type="purchase_order", reference_id=str(order.id),
            )
            item.received_quantity += quantity
            received_batches.append({"item_id": item.id, "batch_id": batch.id, "quantity": quantity, "movement_id": movement.id})
        order.received_date = as_of
    order.status = status
    db.flush()
    record_audit(
        db, user_id=user.id, action="PURCHASE_ORDER_UPDATED", entity_type="purchase_order", entity_id=order.id,
        details={"po_number": order.po_number, "from": previous.value, "to": status.value, "received": received_batches,
                 "expected_date": order.expected_date.isoformat()},
    )
    if status != previous or expected_date is not None:
        run_forecasts(db, user_id=user.id, trigger=f"PO_{status.value}:{order.po_number}")
    return order
