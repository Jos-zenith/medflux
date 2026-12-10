"""Builds the engine's in-memory ``NetworkState`` from the database (read-only)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

import numpy as np
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.engine.network import BatchState, FacilityNode, InboundSupply, MedicineInfo, NetworkState, SeriesState
from app.engine.params import EngineParameters
from app.models import (
    ConsumptionRecord,
    Facility,
    ForecastRun,
    ForecastSnapshot,
    InventoryBatch,
    Medicine,
    PurchaseOrder,
    PurchaseOrderItem,
    StockPolicy,
    StockReservation,
    Supplier,
    TransferItem,
    TransferProposal,
)
from app.models.enums import OPEN_PO_STATUSES, ReservationKind, ReservationStatus, TransferStatus
from app.services.settings_service import get_engine_parameters, get_simulation_date


def load_network_state(
    db: Session,
    *,
    include_history: bool = True,
    medicine_ids: set[int] | None = None,
    params: EngineParameters | None = None,
) -> NetworkState:
    params = params or get_engine_parameters(db)
    as_of = get_simulation_date(db)

    facilities = {
        f.id: FacilityNode(
            f.id, f.code, f.name, f.type.value, f.latitude, f.longitude, f.has_cold_chain,
            legal_entity_id=f.legal_entity_id, legal_entity_name=f.legal_entity_name,
            drug_licence_no=f.drug_licence_no, district=f.district,
        )
        for f in db.scalars(select(Facility).where(Facility.is_active.is_(True)))
    }
    medicine_query = select(Medicine)
    if medicine_ids is not None:
        medicine_query = medicine_query.where(Medicine.id.in_(medicine_ids))
    medicines = {
        m.id: MedicineInfo(
            m.id, m.code, m.display_name, m.unit, m.storage_requirement, float(m.unit_cost), m.is_essential
        )
        for m in db.scalars(medicine_query)
    }

    suppliers = {s.id: s for s in db.scalars(select(Supplier))}
    series: dict[tuple[int, int], SeriesState] = {}
    for policy in db.scalars(select(StockPolicy)):
        if policy.facility_id not in facilities or policy.medicine_id not in medicines:
            continue
        supplier = suppliers[policy.supplier_id]
        series[(policy.facility_id, policy.medicine_id)] = SeriesState(
            facility_id=policy.facility_id,
            medicine_id=policy.medicine_id,
            safety_stock=policy.safety_stock,
            review_period_days=policy.review_period_days,
            supplier_id=supplier.id,
            supplier_name=supplier.name,
            lead_time_days=supplier.lead_time_days,
            lead_time_variability_days=supplier.lead_time_variability_days,
        )

    reservations: dict[tuple[int, ReservationKind], int] = defaultdict(int)
    for batch_id, kind, quantity in db.execute(
        select(StockReservation.batch_id, StockReservation.kind, func.sum(StockReservation.quantity))
        .where(StockReservation.status == ReservationStatus.ACTIVE)
        .group_by(StockReservation.batch_id, StockReservation.kind)
    ):
        reservations[(batch_id, kind)] = int(quantity)

    batch_query = select(InventoryBatch).where(InventoryBatch.quantity > 0)
    if medicine_ids is not None:
        batch_query = batch_query.where(InventoryBatch.medicine_id.in_(medicine_ids))
    batch_expiry: dict[int, date] = {}
    for batch in db.scalars(batch_query):
        key = (batch.facility_id, batch.medicine_id)
        batch_expiry[batch.id] = batch.expiry_date
        if key not in series:
            continue
        series[key].batches.append(
            BatchState(
                batch_id=batch.id,
                batch_no=batch.batch_no,
                quantity=batch.quantity,
                expiry_date=batch.expiry_date,
                manufacturing_date=batch.manufacturing_date,
                reserved_clinical=reservations[(batch.id, ReservationKind.CLINICAL_ALLOCATION)],
                committed_transfer=reservations[(batch.id, ReservationKind.TRANSFER_COMMITMENT)],
            )
        )

    # Confirmed inbound purchase orders (outstanding quantity). Overdue orders get a revised arrival date.
    po_rows = db.execute(
        select(PurchaseOrder, PurchaseOrderItem)
        .join(PurchaseOrderItem, PurchaseOrderItem.order_id == PurchaseOrder.id)
        .where(PurchaseOrder.status.in_(OPEN_PO_STATUSES))
    ).all()
    for order, item in po_rows:
        key = (order.facility_id, item.medicine_id)
        outstanding = item.quantity - item.received_quantity
        if key not in series or outstanding <= 0:
            continue
        overdue = order.expected_date < as_of
        delay = max(1, suppliers[order.supplier_id].lead_time_variability_days)
        series[key].inbound.append(
            InboundSupply(
                ref_type="PO",
                ref_id=str(order.id),
                label=order.po_number,
                quantity=outstanding,
                eta=as_of + timedelta(days=delay) if overdue else order.expected_date,
                overdue=overdue,
                original_eta=order.expected_date,
            )
        )

    # Approved (not yet completed) inbound transfers.
    transfer_rows = db.execute(
        select(TransferProposal, TransferItem)
        .join(TransferItem, TransferItem.proposal_id == TransferProposal.id)
        .where(TransferProposal.status == TransferStatus.APPROVED)
    ).all()
    for proposal, item in transfer_rows:
        key = (proposal.destination_facility_id, proposal.medicine_id)
        if key not in series:
            continue
        series[key].inbound.append(
            InboundSupply(
                ref_type="TRANSFER",
                ref_id=f"{proposal.id}-{item.id}",
                label=proposal.proposal_no,
                quantity=item.quantity,
                eta=proposal.expected_arrival_date or as_of,
                expiry_date=batch_expiry.get(item.batch_id) or item.batch.expiry_date,
            )
        )

    state = NetworkState(as_of=as_of, params=params, facilities=facilities, medicines=medicines, series=series)
    if include_history:
        attach_history(db, state)
    return state


def attach_history(db: Session, state: NetworkState) -> None:
    """Daily consumption arrays over the lookback window, NaN where no record exists."""
    lookback = state.params.forecast.lookback_days
    end = state.history_end
    start = end - timedelta(days=lookback - 1)
    for series in state.series.values():
        series.history = np.full(lookback, np.nan)
    medicine_ids = {key[1] for key in state.series}
    rows = db.execute(
        select(ConsumptionRecord.facility_id, ConsumptionRecord.medicine_id, ConsumptionRecord.date, ConsumptionRecord.quantity)
        .where(and_(ConsumptionRecord.date >= start, ConsumptionRecord.date <= end))
        .where(ConsumptionRecord.medicine_id.in_(medicine_ids))
    )
    for facility_id, medicine_id, day, quantity in rows:
        series = state.series.get((facility_id, medicine_id))
        if series is not None:
            series.history[(day - start).days] = quantity


def latest_forecast_run(db: Session) -> ForecastRun | None:
    return db.scalar(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(1))


def attach_latest_demand(db: Session, state: NetworkState) -> ForecastRun | None:
    """Use stored forecast snapshots (instead of recomputing) for demand and per-series confidence inputs."""
    run = latest_forecast_run(db)
    if run is None:
        return None
    for facility_id, medicine_id, demand, calculation in db.execute(
        select(
            ForecastSnapshot.facility_id,
            ForecastSnapshot.medicine_id,
            ForecastSnapshot.forecast_daily_demand,
            ForecastSnapshot.calculation,
        ).where(ForecastSnapshot.run_id == run.id)
    ):
        key = (facility_id, medicine_id)
        if key in state.series:
            state.demand[key] = demand
            wape = (calculation or {}).get("backtest_wape")
            if wape is not None:
                state.series_wape[key] = wape
    return run
