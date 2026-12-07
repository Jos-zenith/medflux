"""What-if decision simulator.

Runs on a deep copy of one medicine's network state, so it can never mutate operational inventory. It
compares four courses of action for a recipient facility:

A. do nothing; B. redistribute from a donor; C. procure; D. redistribute, then procure the remainder.
"""

from __future__ import annotations

import copy
import math
from datetime import timedelta

from pydantic import BaseModel, Field

from app.engine.network import BatchState, NetworkState, SeriesState
from app.engine.procurement import assess_procurement
from app.engine.projection import Lot, Projection, horizon_to_cover, project_inventory
from app.engine.redistribution import RedistributionContext, TransferCandidate, commit_candidate, evaluate_transfer
from app.engine.risk import classify_stockout_risk
from app.models.enums import TransferMode

SIMULATED_BATCH_ID = -1


class SimulationOverrides(BaseModel):
    recipient_daily_demand: float | None = Field(None, ge=0, le=100000)
    recipient_demand_multiplier: float | None = Field(None, gt=0, le=10)
    recipient_usable_stock: int | None = Field(None, ge=0)
    recipient_safety_stock: int | None = Field(None, ge=0)
    supplier_lead_time_days: int | None = Field(None, ge=1, le=180)
    donor_usable_stock: int | None = Field(None, ge=0)
    donor_safety_stock: int | None = Field(None, ge=0)
    donor_expiry_shift_days: int | None = Field(None, ge=-365, le=365)
    transfer_quantity: int | None = Field(None, ge=1)
    handling_buffer_days: int | None = Field(None, ge=0, le=60)
    horizon_days: int = Field(30, ge=7, le=120)


def set_usable_stock(series: SeriesState, target: int, as_of) -> None:
    """Scale non-expired batches so that usable stock equals ``target``, keeping the expiry profile."""
    live = sorted((b for b in series.batches if not b.is_expired(as_of)), key=lambda b: (b.expiry_date, b.batch_id))
    current = sum(b.usable for b in live)
    if current == 0:
        if target > 0:
            series.batches.append(
                BatchState(
                    batch_id=SIMULATED_BATCH_ID,
                    batch_no="SIM-STOCK",
                    quantity=target,
                    expiry_date=as_of + timedelta(days=365),
                    manufacturing_date=as_of - timedelta(days=180),
                )
            )
        return
    ratio = target / current
    assigned = 0
    for batch in live:
        new_usable = math.floor(batch.usable * ratio)
        batch.quantity = new_usable + batch.reserved_clinical + batch.committed_transfer
        assigned += new_usable
    live[-1].quantity += target - assigned


def _scenario_metrics(
    projection: Projection, horizon: int, safety_stock: int, ctx: RedistributionContext, long_waste: float
) -> dict:
    stockout = projection.stockout_day if projection.stockout_day is not None and projection.stockout_day < horizon else None
    return {
        "days_until_stockout": stockout,
        "stockout_date": (ctx.as_of + timedelta(days=stockout)).isoformat() if stockout is not None else None,
        "cover_days": round(projection.cover_days, 2) if projection.cover_days is not None else None,
        "risk": classify_stockout_risk(projection.stockout_day, ctx.params.risk).value,
        "unmet_demand_units": round(projection.unmet_between(0, horizon), 2),
        "days_short": sum(1 for value in projection.unmet_by_day[:horizon] if value > 0),
        "min_stock": round(projection.min_closing(0, horizon), 2),
        "closing_stock": round(projection.closing_at(horizon - 1), 2),
        "below_safety_stock_days": sum(1 for value in projection.closing_by_day[:horizon] if value < safety_stock),
        "safety_stock": safety_stock,
        "projected_wastage_units": round(long_waste, 2),
    }


def _long_waste(lots: list[Lot], demand: float, ctx: RedistributionContext) -> float:
    horizon = horizon_to_cover(lots, ctx.as_of, minimum=ctx.horizon)
    return project_inventory(lots, demand, ctx.as_of, horizon, record_points=False).total_wasted


def _order_lot(quantity: int, lead_time: int, ctx: RedistributionContext) -> list[Lot]:
    if quantity <= 0:
        return []
    eta = ctx.as_of + timedelta(days=lead_time)
    return [
        Lot(
            lot_id="simulated-order",
            quantity=float(quantity),
            expiry_date=eta + timedelta(days=ctx.shelf_life),
            available_from=eta,
            kind="SIMULATED_ORDER",
        )
    ]


def _transfer_lots(candidate: TransferCandidate, buffer_days: int) -> list[Lot]:
    return [
        Lot(
            lot_id=f"proposed:{a.batch_id}",
            quantity=float(a.quantity),
            expiry_date=a.expiry_date - timedelta(days=buffer_days),
            available_from=candidate.arrival_date,
            kind="PROPOSED_TRANSFER",
            batch_id=a.batch_id,
        )
        for a in candidate.allocations
    ]


def _select_donor(ctx: RedistributionContext, recipient_key: tuple[int, int]) -> TransferCandidate | None:
    candidates = [
        evaluate_transfer(ctx, recipient_key, key, TransferMode.SHORTAGE)
        for key in sorted(ctx.state.series)
        if key != recipient_key
    ]
    feasible = sorted((c for c in candidates if c.feasible), key=lambda c: (-c.benefit, c.donor_id))
    if feasible:
        return feasible[0]
    with_quantity = sorted((c for c in candidates if c.quantity > 0), key=lambda c: -c.quantity)
    return with_quantity[0] if with_quantity else None


def run_what_if(
    state: NetworkState,
    recipient_id: int,
    medicine_id: int,
    donor_id: int | None,
    overrides: SimulationOverrides,
) -> dict:
    working = state.medicine_subset(medicine_id)
    working.params = working.params.model_copy(deep=True)
    if overrides.handling_buffer_days is not None:
        working.params.transfer.handling_buffer_days = overrides.handling_buffer_days
    as_of = working.as_of
    recipient_key = (recipient_id, medicine_id)
    if recipient_key not in working.series:
        raise ValueError("The selected facility does not stock this medicine.")
    recipient = working.series[recipient_key]

    baseline_values = {
        "recipient_daily_demand": round(working.demand_for(recipient_key), 3),
        "recipient_usable_stock": recipient.usable(as_of),
        "recipient_safety_stock": recipient.safety_stock,
        "supplier_lead_time_days": recipient.lead_time_days,
        "handling_buffer_days": state.params.transfer.handling_buffer_days,
    }

    if overrides.recipient_daily_demand is not None:
        recipient.demand_override = overrides.recipient_daily_demand
    elif overrides.recipient_demand_multiplier is not None:
        recipient.demand_override = working.demand_for(recipient_key) * overrides.recipient_demand_multiplier
    if overrides.recipient_usable_stock is not None:
        set_usable_stock(recipient, overrides.recipient_usable_stock, as_of)
    if overrides.recipient_safety_stock is not None:
        recipient.safety_stock = overrides.recipient_safety_stock
    if overrides.supplier_lead_time_days is not None:
        recipient.lead_time_days = overrides.supplier_lead_time_days

    ctx = RedistributionContext(working)
    if donor_id is None:
        auto = _select_donor(ctx, recipient_key)
        donor_id = auto.donor_id if auto else None
        donor_auto_selected = donor_id is not None
    else:
        donor_auto_selected = False
    donor_key = (donor_id, medicine_id) if donor_id is not None else None
    if donor_key is not None and donor_key not in working.series:
        raise ValueError("The selected donor facility does not stock this medicine.")

    if donor_key is not None:
        donor = working.series[donor_key]
        baseline_values.update(
            {
                "donor_usable_stock": donor.usable(as_of),
                "donor_safety_stock": donor.safety_stock,
                "donor_daily_demand": round(working.demand_for(donor_key), 3),
            }
        )
        if overrides.donor_usable_stock is not None:
            set_usable_stock(donor, overrides.donor_usable_stock, as_of)
        if overrides.donor_safety_stock is not None:
            donor.safety_stock = overrides.donor_safety_stock
        if overrides.donor_expiry_shift_days:
            for batch in donor.batches:
                shifted = batch.expiry_date + timedelta(days=overrides.donor_expiry_shift_days)
                batch.expiry_date = max(shifted, batch.manufacturing_date + timedelta(days=1))
        ctx.invalidate(donor_key)

    horizon = overrides.horizon_days
    rec_demand = working.demand_for(recipient_key)
    rec_lots = ctx.lots(recipient_key)
    buffer_days = working.params.transfer.handling_buffer_days
    unit_cost = working.medicines[medicine_id].unit_cost
    tp = working.params.transfer
    run_horizon = max(horizon, ctx.horizon)

    donor_lots = ctx.lots(donor_key) if donor_key else []
    donor_demand = working.demand_for(donor_key) if donor_key else 0.0
    donor_protection = ctx.protection_days(donor_key) if donor_key else 0
    donor_base = project_inventory(donor_lots, donor_demand, as_of, run_horizon) if donor_key else None
    donor_base_waste = _long_waste(donor_lots, donor_demand, ctx) if donor_key else 0.0

    def donor_block(projection: Projection | None, waste: float, usable_after: int | None) -> dict | None:
        if donor_key is None or projection is None:
            return None
        donor_series = working.series[donor_key]
        return {
            "facility_id": donor_key[0],
            "usable_stock": usable_after,
            "min_stock_protection": round(projection.min_closing(0, donor_protection), 2),
            "protection_days": donor_protection,
            "safety_stock": donor_series.safety_stock,
            "safety_stock_respected": projection.min_closing(0, donor_protection) >= donor_series.safety_stock - 1e-6
            and (projection.stockout_day is None or projection.stockout_day >= donor_protection),
            "risk": classify_stockout_risk(projection.stockout_day, working.params.risk).value,
            "days_until_stockout": projection.stockout_day,
            "projected_wastage_units": round(waste, 2),
        }

    def trajectory(rec: Projection, donor: Projection | None) -> list[dict]:
        return [
            {
                "date": (as_of + timedelta(days=i)).isoformat(),
                "recipient_stock": round(rec.closing_by_day[i], 2) if i < len(rec.closing_by_day) else 0.0,
                "recipient_unmet": round(rec.unmet_by_day[i], 2) if i < len(rec.unmet_by_day) else 0.0,
                "donor_stock": round(donor.closing_by_day[i], 2) if donor and i < len(donor.closing_by_day) else None,
            }
            for i in range(horizon)
        ]

    def objective(rec_metrics: dict, donor_waste: float, transport_cost: float) -> float:
        return round(
            tp.weight_unmet_demand * rec_metrics["unmet_demand_units"] * unit_cost
            + tp.weight_wastage * (rec_metrics["projected_wastage_units"] + donor_waste) * unit_cost
            + tp.weight_transport_cost * transport_cost,
            2,
        )

    scenarios: list[dict] = []

    # A — do nothing
    rec_a = project_inventory(rec_lots, rec_demand, as_of, run_horizon)
    metrics_a = _scenario_metrics(rec_a, horizon, recipient.safety_stock, ctx, _long_waste(rec_lots, rec_demand, ctx))
    scenarios.append(
        {
            "key": "DO_NOTHING",
            "label": "A. Do nothing",
            "recipient": metrics_a,
            "donor": donor_block(donor_base, donor_base_waste, working.series[donor_key].usable(as_of) if donor_key else None),
            "transfer": None,
            "procurement": None,
            "transport_cost": 0.0,
            "objective": objective(metrics_a, donor_base_waste, 0.0),
            "trajectory": trajectory(rec_a, donor_base),
        }
    )

    # B — redistribute
    candidate: TransferCandidate | None = None
    if donor_key is not None:
        candidate = evaluate_transfer(
            ctx, recipient_key, donor_key, TransferMode.SHORTAGE, requested_quantity=overrides.transfer_quantity
        )
    if candidate is not None and candidate.quantity > 0:
        rec_b_lots = rec_lots + _transfer_lots(candidate, buffer_days)
        rec_b = project_inventory(rec_b_lots, rec_demand, as_of, run_horizon)
        donor_b_lots = []
        taken = {a.batch_id: a.quantity for a in candidate.allocations}
        for lot in donor_lots:
            left = lot.quantity - taken.get(lot.batch_id, 0) if lot.batch_id is not None else lot.quantity
            if left > 0:
                donor_b_lots.append(Lot(lot.lot_id, left, lot.expiry_date, lot.available_from, lot.kind, lot.batch_id))
        donor_b = project_inventory(donor_b_lots, donor_demand, as_of, run_horizon)
        donor_b_waste = _long_waste(donor_b_lots, donor_demand, ctx)
        metrics_b = _scenario_metrics(rec_b, horizon, recipient.safety_stock, ctx, _long_waste(rec_b_lots, rec_demand, ctx))
        scenarios.append(
            {
                "key": "REDISTRIBUTE",
                "label": "B. Redistribute existing stock",
                "recipient": metrics_b,
                "donor": donor_block(donor_b, donor_b_waste, working.series[donor_key].usable(as_of) - candidate.quantity),
                "transfer": candidate.to_dict(),
                "procurement": None,
                "transport_cost": round(candidate.transport.cost, 2) if candidate.transport else 0.0,
                "objective": objective(metrics_b, donor_b_waste, candidate.transport.cost if candidate.transport else 0.0),
                "trajectory": trajectory(rec_b, donor_b),
            }
        )
    else:
        scenarios.append(
            {
                "key": "REDISTRIBUTE",
                "label": "B. Redistribute existing stock",
                "unavailable": True,
                "reason": (
                    "; ".join(candidate.rejection_reasons)
                    if candidate is not None and candidate.rejection_reasons
                    else "No facility in the network can supply this medicine under the current constraints."
                ),
                "transfer": candidate.to_dict() if candidate is not None else None,
            }
        )

    # C — procure
    procurement = assess_procurement(working, recipient_key, lead_time_override=overrides.supplier_lead_time_days)
    order_lots = _order_lot(procurement.recommended_quantity, procurement.lead_time_days, ctx)
    rec_c_lots = rec_lots + order_lots
    rec_c = project_inventory(rec_c_lots, rec_demand, as_of, run_horizon)
    metrics_c = _scenario_metrics(rec_c, horizon, recipient.safety_stock, ctx, _long_waste(rec_c_lots, rec_demand, ctx))
    procurement_block = {
        "quantity": procurement.recommended_quantity,
        "lead_time_days": procurement.lead_time_days,
        "arrival_date": (as_of + timedelta(days=procurement.lead_time_days)).isoformat(),
        "priority": procurement.priority.value if procurement.priority else None,
        "reason": procurement.priority_reason,
        "spend": round(procurement.recommended_quantity * unit_cost, 2),
        "calculation": procurement.calculation(),
    }
    scenarios.append(
        {
            "key": "PROCURE",
            "label": "C. Procure additional stock",
            "recipient": metrics_c,
            "donor": donor_block(donor_base, donor_base_waste, working.series[donor_key].usable(as_of) if donor_key else None),
            "transfer": None,
            "procurement": procurement_block,
            "transport_cost": 0.0,
            "objective": objective(metrics_c, donor_base_waste, 0.0),
            "trajectory": trajectory(rec_c, donor_base),
        }
    )

    # D — redistribute now, procure the remainder
    if candidate is not None and candidate.quantity > 0 and candidate.feasible:
        combined_state = copy.deepcopy(working)
        combined_ctx = RedistributionContext(combined_state)
        commit_candidate(combined_ctx, candidate)
        remainder = assess_procurement(
            combined_state, recipient_key, lead_time_override=overrides.supplier_lead_time_days
        )
        rec_d_lots = rec_lots + _transfer_lots(candidate, buffer_days) + _order_lot(
            remainder.recommended_quantity, remainder.lead_time_days, ctx
        )
        rec_d = project_inventory(rec_d_lots, rec_demand, as_of, run_horizon)
        metrics_d = _scenario_metrics(rec_d, horizon, recipient.safety_stock, ctx, _long_waste(rec_d_lots, rec_demand, ctx))
        donor_b_entry = next(s for s in scenarios if s["key"] == "REDISTRIBUTE")
        scenarios.append(
            {
                "key": "COMBINED",
                "label": "D. Redistribute, then procure the remainder",
                "recipient": metrics_d,
                "donor": donor_b_entry["donor"],
                "transfer": {"quantity": candidate.quantity, "donor_id": candidate.donor_id},
                "procurement": {
                    "quantity": remainder.recommended_quantity,
                    "lead_time_days": remainder.lead_time_days,
                    "arrival_date": (as_of + timedelta(days=remainder.lead_time_days)).isoformat(),
                    "spend": round(remainder.recommended_quantity * unit_cost, 2),
                },
                "transport_cost": donor_b_entry["transport_cost"],
                "objective": objective(
                    metrics_d,
                    donor_b_entry["donor"]["projected_wastage_units"] if donor_b_entry["donor"] else 0.0,
                    donor_b_entry["transport_cost"],
                ),
                "trajectory": trajectory(rec_d, None),
            }
        )

    available = [s for s in scenarios if not s.get("unavailable")]
    best = min(
        available,
        key=lambda s: (s["recipient"]["unmet_demand_units"], s["objective"], s["key"] != "REDISTRIBUTE"),
    )
    return {
        "as_of": as_of.isoformat(),
        "horizon_days": horizon,
        "recipient_id": recipient_id,
        "medicine_id": medicine_id,
        "donor_id": donor_id,
        "donor_auto_selected": donor_auto_selected,
        "unit_cost": unit_cost,
        "baseline_values": baseline_values,
        "applied_overrides": overrides.model_dump(exclude_none=True),
        "scenarios": scenarios,
        "best_scenario": best["key"],
        "objective_formula": "J = w_u·unmet·p + w_w·wastage·p + w_c·transport cost (lower is better)",
        "simulated": True,
    }
