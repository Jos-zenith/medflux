"""Module C — smart resource redistribution.

For a recipient facility and a candidate donor (same medicine), the engine:

0. checks that the transfer is legal to execute: stock moves routinely only between facilities of the same
   legal entity (see ``app.engine.compliance``). This runs before any quantity is searched;
1. checks catalogue compatibility, storage/cold-chain compatibility and transit time;
2. selects eligible donor batches (never expired; enough shelf life left after transit plus the handling
   buffer), preferring batches the donor is projected to waste, then First-Expiry-First-Out;
3. computes each limit of  Q = min(donor surplus, recipient need, expiry-safe quantity, logistics cap):
   - donor surplus: the largest quantity for which the donor's own FEFO projection never drops below its
     safety stock and never stocks out during its protection horizon (max of a configured minimum and its
     supplier lead time + review period);
   - recipient need (SHORTAGE mode): unmet demand from arrival to the end of the target cover window plus
     any shortfall against safety stock at the end of that window;
   - expiry-safe: the largest quantity the recipient consumes before (expiry − handling buffer) without
     increasing wastage of its own stock;
   - logistics cap: maximum units per transfer;
4. verifies the chosen quantity with exact projections of both facilities and scores it with the
   multi-objective function J = w_u·U + w_w·W + w_c·C + w_r·R (all in currency).

Each limit is found by binary search over exact projections; the constraints are monotone in quantity.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from app.engine.compliance import LegalityVerdict, assess_legality
from app.engine.logistics import TransportEstimate, estimate_transport
from app.engine.network import BatchState, InboundSupply, NetworkState
from app.engine.projection import Lot, Projection, horizon_to_cover, project_inventory
from app.engine.risk import classify_stockout_risk
from app.models.enums import RISK_ORDER, RiskLevel, TransferMode

WASTE_TOLERANCE_UNITS = 0.5
STOCK_TOLERANCE_UNITS = 1e-6


@dataclass
class ConstraintCheck:
    code: str
    label: str
    passed: bool
    detail: str
    value: float | None = None
    limit: float | None = None


@dataclass
class Allocation:
    batch_id: int
    batch_no: str
    expiry_date: date
    quantity: int
    donor_projected_waste: float

    def to_dict(self) -> dict:
        data = asdict(self)
        data["expiry_date"] = self.expiry_date.isoformat()
        data["donor_projected_waste"] = round(self.donor_projected_waste, 2)
        return data


@dataclass
class TransferCandidate:
    mode: TransferMode
    medicine_id: int
    recipient_id: int
    donor_id: int
    feasible: bool = False
    quantity: int = 0
    requested_quantity: int | None = None
    components: dict = field(default_factory=dict)
    binding_constraint: str | None = None
    checks: list[ConstraintCheck] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)
    excluded_batches: list[str] = field(default_factory=list)
    allocations: list[Allocation] = field(default_factory=list)
    transport: TransportEstimate | None = None
    recipient_impact: dict | None = None
    donor_impact: dict | None = None
    objective: dict | None = None
    unavoidable_shortfall_units: float = 0.0
    arrival_date: date | None = None
    # Compliance verdict for the donor/recipient pair (who owns each facility). Always set once the pair is valid.
    legality: LegalityVerdict | None = None
    # Projections kept in memory for the simulator / closed-loop views (not serialised).
    recipient_projection_after: Projection | None = field(default=None, repr=False)
    donor_projection_after: Projection | None = field(default=None, repr=False)

    @property
    def benefit(self) -> float:
        return self.objective["improvement"] if self.objective else float("-inf")

    def to_dict(self) -> dict:
        return {
            "mode": self.mode.value,
            "medicine_id": self.medicine_id,
            "recipient_id": self.recipient_id,
            "donor_id": self.donor_id,
            "feasible": self.feasible,
            "quantity": self.quantity,
            "requested_quantity": self.requested_quantity,
            "components": self.components,
            "binding_constraint": self.binding_constraint,
            "checks": [asdict(check) for check in self.checks],
            "rejection_reasons": self.rejection_reasons,
            "excluded_batches": self.excluded_batches,
            "allocations": [allocation.to_dict() for allocation in self.allocations],
            "transport": self.transport.to_dict() if self.transport else None,
            "recipient_impact": self.recipient_impact,
            "donor_impact": self.donor_impact,
            "objective": self.objective,
            "unavoidable_shortfall_units": round(self.unavoidable_shortfall_units, 2),
            "arrival_date": self.arrival_date.isoformat() if self.arrival_date else None,
            "legality": self.legality.to_dict() if self.legality else None,
        }

    def summary(self) -> dict:
        """Compact form used when listing alternatives and rejected donors."""
        return {
            "donor_id": self.donor_id,
            "feasible": self.feasible,
            "quantity": self.quantity,
            "binding_constraint": self.binding_constraint,
            "improvement": round(self.objective["improvement"], 2) if self.objective else None,
            "transit_days": self.transport.transit_days if self.transport else None,
            "transport_cost": round(self.transport.cost, 2) if self.transport else None,
            "components": self.components,
            "rejection_reasons": self.rejection_reasons,
            "legality_mode": self.legality.mode.value if self.legality else None,
        }


def max_feasible(predicate: Callable[[int], bool], upper: int) -> int:
    """Largest integer q in [0, upper] with predicate(q) true, for a monotone predicate."""
    if upper <= 0 or not predicate(0):
        return 0
    if predicate(upper):
        return upper
    low, high = 0, upper  # predicate(low) true, predicate(high) false
    while high - low > 1:
        mid = (low + high) // 2
        if predicate(mid):
            low = mid
        else:
            high = mid
    return low


class RedistributionContext:
    """Caches baseline projections for one (mutable) network state."""

    def __init__(self, state: NetworkState):
        self.state = state
        self.params = state.params
        self.as_of = state.as_of
        self.shelf_life = state.params.forecast.assumed_shelf_life_days_for_inbound
        self.horizon = state.params.forecast.projection_horizon_days
        self._baseline: dict[tuple[int, int], Projection] = {}
        self._long: dict[tuple[int, int], Projection] = {}

    def lots(self, key: tuple[int, int]) -> list[Lot]:
        return self.state.series[key].lots(self.as_of, self.shelf_life)

    def demand(self, key: tuple[int, int]) -> float:
        return self.state.demand_for(key)

    def baseline(self, key: tuple[int, int]) -> Projection:
        if key not in self._baseline:
            self._baseline[key] = project_inventory(self.lots(key), self.demand(key), self.as_of, self.horizon)
        return self._baseline[key]

    def long_projection(self, key: tuple[int, int]) -> Projection:
        """Projection long enough to resolve every lot (for wastage)."""
        if key not in self._long:
            lots = self.lots(key)
            horizon = horizon_to_cover(lots, self.as_of, minimum=self.horizon)
            self._long[key] = project_inventory(lots, self.demand(key), self.as_of, horizon, record_points=False)
        return self._long[key]

    def protection_days(self, key: tuple[int, int]) -> int:
        series = self.state.series[key]
        return max(self.params.transfer.donor_min_protection_days, series.lead_time_days + series.review_period_days)

    def risk(self, key: tuple[int, int]) -> RiskLevel:
        return classify_stockout_risk(self.baseline(key).stockout_day, self.params.risk)

    def invalidate(self, *keys: tuple[int, int]) -> None:
        for key in keys:
            self._baseline.pop(key, None)
            self._long.pop(key, None)


def _allocate(eligible: list[tuple[BatchState, float]], quantity: int) -> list[Allocation]:
    allocations: list[Allocation] = []
    remaining = quantity
    for batch, waste in eligible:
        if remaining <= 0:
            break
        take = min(batch.usable, remaining)
        if take > 0:
            allocations.append(Allocation(batch.batch_id, batch.batch_no, batch.expiry_date, take, waste))
            remaining -= take
    return allocations


def _reduce_lots(lots: list[Lot], allocations: list[Allocation]) -> list[Lot]:
    taken = {a.batch_id: a.quantity for a in allocations}
    reduced = []
    for lot in lots:
        if lot.batch_id is not None and lot.batch_id in taken:
            remaining = lot.quantity - taken[lot.batch_id]
            if remaining > 0:
                reduced.append(Lot(lot.lot_id, remaining, lot.expiry_date, lot.available_from, lot.kind, lot.batch_id))
        else:
            reduced.append(lot)
    return reduced


def _added_lots(allocations: list[Allocation], arrival: date, buffer_days: int) -> list[Lot]:
    return [
        Lot(
            lot_id=f"proposed:{a.batch_id}",
            quantity=float(a.quantity),
            expiry_date=a.expiry_date - timedelta(days=buffer_days),
            available_from=arrival,
            kind="PROPOSED_TRANSFER",
            batch_id=a.batch_id,
        )
        for a in allocations
    ]


def _side_metrics(projection: Projection, ctx: RedistributionContext, window_days: int, safety_stock: int) -> dict:
    risk = classify_stockout_risk(projection.stockout_day, ctx.params.risk)
    return {
        "days_until_stockout": projection.stockout_day,
        "stockout_date": projection.stockout_date.isoformat() if projection.stockout_date else None,
        "cover_days": round(projection.cover_days, 2) if projection.cover_days is not None else None,
        "risk": risk.value,
        "unmet_demand_window": round(projection.unmet_between(0, window_days), 2),
        "min_stock_window": round(projection.min_closing(0, window_days), 2),
        "closing_stock_window_end": round(projection.closing_at(window_days - 1), 2),
        "safety_stock": safety_stock,
        "window_days": window_days,
    }


def evaluate_transfer(
    ctx: RedistributionContext,
    recipient_key: tuple[int, int],
    donor_key: tuple[int, int],
    mode: TransferMode = TransferMode.SHORTAGE,
    *,
    requested_quantity: int | None = None,
    batch_filter: set[int] | None = None,
    fixed_allocations: dict[int, int] | None = None,
) -> TransferCandidate:
    """Evaluate one donor → recipient transfer.

    ``requested_quantity`` evaluates a user-specified quantity (simulator, manual proposals);
    ``fixed_allocations`` (batch_id → units) re-verifies an existing proposal's exact batches at approval.
    """
    if fixed_allocations is not None:
        batch_filter = set(fixed_allocations)
        requested_quantity = sum(fixed_allocations.values())
    state = ctx.state
    tp = ctx.params.transfer
    as_of = ctx.as_of
    medicine_id = recipient_key[1]
    medicine = state.medicines[medicine_id]
    recipient_facility = state.facilities[recipient_key[0]]
    donor_facility = state.facilities[donor_key[0]]
    candidate = TransferCandidate(
        mode=mode,
        medicine_id=medicine_id,
        recipient_id=recipient_key[0],
        donor_id=donor_key[0],
        requested_quantity=requested_quantity,
    )
    checks = candidate.checks

    def reject(reason: str) -> TransferCandidate:
        candidate.feasible = False
        candidate.rejection_reasons.append(reason)
        return candidate

    if donor_key == recipient_key or donor_key[1] != medicine_id:
        return reject("Donor and recipient must be different facilities holding the same medicine.")

    # Legality first: a transfer that is not legal to execute is never sized, scored or proposed.
    legality = assess_legality(donor_facility, recipient_facility, state.patient_needs, medicine_id=medicine_id)
    candidate.legality = legality
    checks.append(
        ConstraintCheck(
            "TRANSFER_LEGALITY",
            "Legal to execute (facility ownership)",
            legality.permits_transfer,
            f"{legality.reason}. {legality.detail}",
        )
    )
    if not legality.permits_transfer:
        return reject(legality.reason)

    checks.append(
        ConstraintCheck(
            "MEDICINE_MATCH",
            "Same medicine, strength and dosage form",
            True,
            f"Identical catalogue item: {medicine.name}.",
        )
    )

    transport = estimate_transport(donor_facility, recipient_facility, medicine.storage, tp)
    candidate.transport = transport
    checks.append(
        ConstraintCheck(
            "STORAGE_COMPATIBLE",
            "Storage and cold-chain compatibility",
            transport.storage_ok,
            " ".join(transport.storage_issues)
            or (
                "Cold chain available at both facilities within the validated drive time."
                if transport.cold_chain_required
                else f"{medicine.storage.value.replace('_', ' ').title()} storage; no cold chain required."
            ),
        )
    )
    checks.append(
        ConstraintCheck(
            "TRANSIT_TIME",
            "Transport duration",
            transport.transit_ok,
            " ".join(transport.transit_issues)
            or f"{transport.road_km:.0f} km by road, {transport.transit_days} day(s) including dispatch.",
            value=transport.transit_days,
            limit=tp.max_transit_days,
        )
    )
    if not transport.storage_ok:
        return reject(" ".join(transport.storage_issues))
    if not transport.transit_ok:
        return reject(" ".join(transport.transit_issues))

    arrival_index = transport.transit_days
    arrival_date = as_of + timedelta(days=arrival_index)
    candidate.arrival_date = arrival_date
    donor_series = state.series[donor_key]
    recipient_series = state.series[recipient_key]

    # --- Eligible donor batches -------------------------------------------------------------
    donor_long = ctx.long_projection(donor_key)
    eligible: list[tuple[BatchState, float]] = []
    for batch in sorted(donor_series.batches, key=lambda b: (b.expiry_date, b.batch_id)):
        if batch_filter is not None and batch.batch_id not in batch_filter:
            continue
        if batch.is_expired(as_of):
            candidate.excluded_batches.append(f"{batch.batch_no}: expired on {batch.expiry_date.isoformat()} — never transferable.")
            continue
        if batch.usable <= 0:
            candidate.excluded_batches.append(f"{batch.batch_no}: fully reserved or committed.")
            continue
        usable_window = (batch.expiry_date - arrival_date).days - tp.handling_buffer_days
        if usable_window < tp.min_usable_days_at_recipient:
            candidate.excluded_batches.append(
                f"{batch.batch_no}: only {max(usable_window, 0)} usable day(s) after arrival and the "
                f"{tp.handling_buffer_days}-day handling buffer (minimum {tp.min_usable_days_at_recipient})."
            )
            continue
        outcome = donor_long.lots.get(f"batch:{batch.batch_id}")
        eligible.append((batch, outcome.wasted if outcome else 0.0))
    # Batches the donor would waste go first; then First-Expiry-First-Out.
    eligible.sort(key=lambda item: (0 if item[1] > WASTE_TOLERANCE_UNITS else 1, item[0].expiry_date, item[0].batch_id))
    available = sum(batch.usable for batch, _ in eligible)
    checks.append(
        ConstraintCheck(
            "BATCH_ELIGIBILITY",
            "Batch expiry and availability",
            available > 0,
            f"{len(eligible)} eligible batch(es) with {available} transferable units."
            + (f" Excluded: {' '.join(candidate.excluded_batches)}" if candidate.excluded_batches else ""),
            value=available,
        )
    )
    if available <= 0:
        return reject("No donor batch is unexpired, unreserved and has enough shelf life left for the recipient.")

    # --- Donor surplus (safety stock preserved over protection horizon) ----------------------
    donor_demand = ctx.demand(donor_key)
    donor_lots = ctx.lots(donor_key)
    protection = ctx.protection_days(donor_key)
    donor_ss = donor_series.safety_stock

    def donor_projection(allocations: list[Allocation], horizon: int, record: bool = False) -> Projection:
        return project_inventory(_reduce_lots(donor_lots, allocations), donor_demand, as_of, horizon, record_points=record)

    def donor_safe(allocations: list[Allocation]) -> tuple[bool, float]:
        projection = donor_projection(allocations, protection)
        minimum = projection.min_closing(0, protection)
        return projection.stockout_day is None and minimum >= donor_ss - STOCK_TOLERANCE_UNITS, minimum

    donor_surplus = max_feasible(lambda q: donor_safe(_allocate(eligible, q))[0], available)

    # --- Recipient need ----------------------------------------------------------------------
    recipient_demand = ctx.demand(recipient_key)
    recipient_baseline = ctx.baseline(recipient_key)
    window_end = arrival_index + tp.recipient_target_cover_days
    candidate.unavoidable_shortfall_units = recipient_baseline.unmet_between(0, arrival_index)
    if mode == TransferMode.SHORTAGE:
        need_raw = recipient_baseline.unmet_between(arrival_index, window_end) + max(
            0.0, recipient_series.safety_stock - recipient_baseline.closing_at(window_end - 1)
        )
        need_label = "Recipient need"
        need_detail = (
            f"Unmet demand from arrival (day {arrival_index}) to day {window_end} plus top-up to safety stock "
            f"({recipient_series.safety_stock})."
        )
    else:
        need_raw = sum(waste for _, waste in eligible if waste > WASTE_TOLERANCE_UNITS)
        need_label = "Donor surplus at risk of expiry"
        need_detail = "Units the donor is projected to waste before expiry (eligible batches)."
    need = int(math.ceil(need_raw - 1e-9)) if need_raw > 0 else 0

    # --- Expiry-safe quantity at the recipient -------------------------------------------------
    recipient_lots = ctx.lots(recipient_key)
    recipient_own_waste = ctx.long_projection(recipient_key).total_wasted

    def recipient_projection(allocations: list[Allocation]) -> Projection:
        lots = recipient_lots + _added_lots(allocations, arrival_date, tp.handling_buffer_days)
        horizon = horizon_to_cover(lots, as_of, minimum=window_end + 1)
        return project_inventory(lots, recipient_demand, as_of, horizon, record_points=False)

    def expiry_verdict(allocations: list[Allocation]) -> tuple[bool, float, float]:
        projection = recipient_projection(allocations)
        transferred_waste = projection.wasted_for({"PROPOSED_TRANSFER"})
        own_waste_increase = projection.total_wasted - transferred_waste - recipient_own_waste
        ok = transferred_waste <= WASTE_TOLERANCE_UNITS and own_waste_increase <= WASTE_TOLERANCE_UNITS
        return ok, transferred_waste, own_waste_increase

    expiry_safe = max_feasible(lambda q: expiry_verdict(_allocate(eligible, q))[0], available)
    logistics_cap = tp.max_units_per_transfer

    components = {
        "donor_surplus": donor_surplus,
        "recipient_need": need,
        "expiry_safe": expiry_safe,
        "logistics_cap": logistics_cap,
    }
    candidate.components = {
        **components,
        "available_in_eligible_batches": available,
        "donor_protection_days": protection,
        "recipient_window_days": window_end,
        "need_basis": need_label,
    }
    feasible_quantity = min(components.values())
    candidate.binding_constraint = min(components, key=lambda name: (components[name], name))

    if need <= 0 and fixed_allocations is None:
        candidate.quantity = 0
        return reject(
            "Recipient need is already covered by stock and confirmed inbound supply."
            if mode == TransferMode.SHORTAGE
            else "Donor has no projected expiry wastage in eligible batches."
        )
    if requested_quantity is None and fixed_allocations is None and feasible_quantity < tp.min_transfer_units:
        candidate.quantity = feasible_quantity
        reasons = {
            "donor_surplus": f"Donor would fall below safety stock ({donor_ss}) within {protection} days.",
            "expiry_safe": "Recipient cannot consume the eligible batches before expiry (including handling buffer).",
            "recipient_need": "Recipient need is below the minimum transfer quantity.",
            "logistics_cap": "Logistics cap too low.",
        }
        return reject(reasons[candidate.binding_constraint or "donor_surplus"])

    # The allocation actually evaluated: pinned (an existing proposal being approved) or the engine's choice.
    allocation_issues: list[str] = []
    if fixed_allocations is not None:
        eligible_by_id = {batch.batch_id: (batch, waste) for batch, waste in eligible}
        allocations = []
        for batch_id, pinned in fixed_allocations.items():
            if batch_id not in eligible_by_id:
                allocation_issues.append(f"Batch {batch_id} is no longer eligible (expired, reserved or too close to expiry).")
                continue
            batch, waste = eligible_by_id[batch_id]
            if pinned > batch.usable:
                allocation_issues.append(f"Batch {batch.batch_no} has only {batch.usable} unreserved units (needs {pinned}).")
            allocations.append(Allocation(batch.batch_id, batch.batch_no, batch.expiry_date, pinned, waste))
    else:
        target = feasible_quantity if requested_quantity is None else min(requested_quantity, available)
        allocations = _allocate(eligible, target)
    candidate.allocations = allocations
    quantity = sum(a.quantity for a in allocations)
    candidate.quantity = quantity

    # Exact verification of this allocation (not just a comparison with the reported limits).
    donor_ok, donor_min_stock = donor_safe(allocations)
    expiry_ok, transferred_waste, own_waste_increase = expiry_verdict(allocations)
    requested_note = f" Requested {requested_quantity}." if requested_quantity is not None else ""
    checks.extend(
        [
            ConstraintCheck(
                "DONOR_SAFETY_STOCK", "Donor safety stock preserved", donor_ok,
                f"Projected donor minimum over {protection} days: {donor_min_stock:.0f} units vs safety stock "
                f"{donor_ss}; max releasable {donor_surplus}.",
                value=round(donor_min_stock, 2), limit=donor_ss,
            ),
            ConstraintCheck(
                "RECIPIENT_NEED", need_label, 0 < quantity <= need,
                need_detail + f" Need = {need}.{requested_note}", value=quantity, limit=need,
            ),
            ConstraintCheck(
                "EXPIRY_SAFE", "Consumed before expiry at recipient", expiry_ok,
                f"Units left unconsumed at (expiry − {tp.handling_buffer_days} days): {transferred_waste:.1f}; change in "
                f"recipient's own wastage: {own_waste_increase:+.1f}. Max expiry-safe quantity {expiry_safe}.",
                value=round(transferred_waste, 2), limit=WASTE_TOLERANCE_UNITS,
            ),
            ConstraintCheck(
                "LOGISTICS_CAP", "Maximum units per transfer", quantity <= logistics_cap,
                f"Cap {logistics_cap} units per transfer.", value=quantity, limit=logistics_cap,
            ),
            ConstraintCheck(
                "AVAILABLE_STOCK", "Within eligible donor stock",
                not allocation_issues and (requested_quantity is None or requested_quantity <= available),
                " ".join(allocation_issues) or f"{available} units in eligible batches.", value=quantity, limit=available,
            ),
            ConstraintCheck(
                "MIN_QUANTITY", "Worth moving", quantity >= tp.min_transfer_units,
                f"Minimum transfer {tp.min_transfer_units} units.", value=quantity, limit=tp.min_transfer_units,
            ),
        ]
    )
    if quantity <= 0:
        return reject("No quantity could be allocated from eligible donor batches.")

    # --- Exact before/after verification and objective ----------------------------------------
    horizon = ctx.horizon
    recipient_after = project_inventory(
        recipient_lots + _added_lots(allocations, arrival_date, tp.handling_buffer_days), recipient_demand, as_of, horizon
    )
    donor_after = donor_projection(allocations, horizon, record=True)
    candidate.recipient_projection_after = recipient_after
    candidate.donor_projection_after = donor_after
    donor_before = ctx.baseline(donor_key)

    recipient_waste_after = recipient_projection(allocations).total_wasted
    donor_lots_after = _reduce_lots(donor_lots, allocations)
    donor_waste_after = project_inventory(
        donor_lots_after, donor_demand, as_of, horizon_to_cover(donor_lots_after, as_of, minimum=horizon), record_points=False
    ).total_wasted
    donor_waste_before = donor_long.total_wasted
    recipient_waste_before = recipient_own_waste

    candidate.recipient_impact = {
        "before": _side_metrics(recipient_baseline, ctx, window_end, recipient_series.safety_stock),
        "after": _side_metrics(recipient_after, ctx, window_end, recipient_series.safety_stock),
        "daily_demand": round(recipient_demand, 3),
        "usable_stock": recipient_series.usable(as_of),
        "projected_wastage_before": round(recipient_waste_before, 2),
        "projected_wastage_after": round(recipient_waste_after, 2),
    }
    candidate.donor_impact = {
        "before": _side_metrics(donor_before, ctx, protection, donor_ss),
        "after": _side_metrics(donor_after, ctx, protection, donor_ss),
        "daily_demand": round(donor_demand, 3),
        "usable_stock": donor_series.usable(as_of),
        "usable_stock_after": donor_series.usable(as_of) - candidate.quantity,
        "projected_wastage_before": round(donor_waste_before, 2),
        "projected_wastage_after": round(donor_waste_after, 2),
    }

    unit_cost = medicine.unit_cost
    buffer_level = donor_ss + donor_demand * tp.donor_buffer_days
    erosion_before = max(0.0, buffer_level - donor_before.min_closing(0, protection))
    erosion_after = max(0.0, buffer_level - donor_after.min_closing(0, protection))
    unmet_before = recipient_baseline.unmet_between(0, window_end)
    unmet_after = recipient_after.unmet_between(0, window_end)
    waste_before = donor_waste_before + recipient_waste_before
    waste_after = donor_waste_after + recipient_waste_after
    donor_risk_units = max(0.0, erosion_after - erosion_before)

    u_term = tp.weight_unmet_demand * unmet_after * unit_cost
    w_term = tp.weight_wastage * waste_after * unit_cost
    c_term = tp.weight_transport_cost * transport.cost
    r_term = tp.weight_donor_risk * donor_risk_units * unit_cost
    j_after = u_term + w_term + c_term + r_term
    j_before = tp.weight_unmet_demand * unmet_before * unit_cost + tp.weight_wastage * waste_before * unit_cost
    candidate.objective = {
        "formula": "J = w_u·U·p + w_w·W·p + w_c·C + w_r·R·p  (p = unit cost)",
        "weights": {
            "w_u": tp.weight_unmet_demand,
            "w_w": tp.weight_wastage,
            "w_c": tp.weight_transport_cost,
            "w_r": tp.weight_donor_risk,
        },
        "unit_cost": unit_cost,
        "U_unmet_units": {"before": round(unmet_before, 2), "after": round(unmet_after, 2)},
        "W_wastage_units": {"before": round(waste_before, 2), "after": round(waste_after, 2)},
        "C_transport_cost": round(transport.cost, 2),
        "R_donor_buffer_erosion_units": round(donor_risk_units, 2),
        "J_do_nothing": round(j_before, 2),
        "J_transfer": round(j_after, 2),
        "improvement": round(j_before - j_after, 2),
        "terms": {"U": round(u_term, 2), "W": round(w_term, 2), "C": round(c_term, 2), "R": round(r_term, 2)},
    }

    all_checks_pass = all(check.passed for check in checks)
    if requested_quantity is None and candidate.objective["improvement"] <= 0:
        return reject(
            "No net benefit: the value of shortage and wastage avoided does not exceed transport cost and donor risk."
        )
    candidate.feasible = all_checks_pass
    if not all_checks_pass:
        candidate.rejection_reasons.extend(
            f"{check.label}: {check.detail}" for check in checks if not check.passed
        )
    return candidate


@dataclass
class RecipientPlan:
    mode: TransferMode
    recipient_key: tuple[int, int]
    risk: RiskLevel
    days_until_stockout: int | None
    selected: list[TransferCandidate] = field(default_factory=list)
    alternatives: list[TransferCandidate] = field(default_factory=list)
    rejected: list[TransferCandidate] = field(default_factory=list)
    donor_key: tuple[int, int] | None = None  # for wastage-prevention plans


@dataclass
class RedistributionPlan:
    plans: list[RecipientPlan] = field(default_factory=list)
    pairs_evaluated: int = 0
    recipients_considered: int = 0

    @property
    def selected(self) -> list[tuple[RecipientPlan, TransferCandidate]]:
        return [(plan, candidate) for plan in self.plans for candidate in plan.selected]


def commit_candidate(ctx: RedistributionContext, candidate: TransferCandidate) -> None:
    """Apply a selected transfer to the working state so later decisions see it."""
    medicine_id = candidate.medicine_id
    donor_key = (candidate.donor_id, medicine_id)
    recipient_key = (candidate.recipient_id, medicine_id)
    donor = ctx.state.series[donor_key]
    by_batch = {batch.batch_id: batch for batch in donor.batches}
    for allocation in candidate.allocations:
        by_batch[allocation.batch_id].committed_transfer += allocation.quantity
        ctx.state.series[recipient_key].inbound.append(
            InboundSupply(
                ref_type="PROPOSED_TRANSFER",
                ref_id=f"{candidate.donor_id}-{allocation.batch_id}",
                label=f"Proposed transfer of batch {allocation.batch_no}",
                quantity=allocation.quantity,
                eta=candidate.arrival_date or ctx.as_of,
                expiry_date=allocation.expiry_date,
            )
        )
    ctx.invalidate(donor_key, recipient_key)


def plan_medicine(state: NetworkState, medicine_id: int) -> RedistributionPlan:
    """Greedy network allocation for one medicine: most urgent recipients first, best donor by improvement."""
    working = state.medicine_subset(medicine_id)
    ctx = RedistributionContext(working)
    tp = working.params.transfer
    plan = RedistributionPlan()
    keys = sorted(working.series)
    if len(keys) < 2:
        return plan

    trigger = {RiskLevel(level) for level in tp.trigger_risk_levels}
    recipients = [key for key in keys if ctx.demand(key) > 0 and ctx.risk(key) in trigger]
    recipients.sort(
        key=lambda key: (
            ctx.baseline(key).stockout_day if ctx.baseline(key).stockout_day is not None else 10**6,
            -ctx.baseline(key).total_unmet,
            key,
        )
    )
    plan.recipients_considered = len(recipients)

    for recipient_key in recipients:
        record = RecipientPlan(
            mode=TransferMode.SHORTAGE,
            recipient_key=recipient_key,
            risk=ctx.risk(recipient_key),
            days_until_stockout=ctx.baseline(recipient_key).stockout_day,
        )
        for _ in range(tp.max_donors_per_recipient):
            candidates = [
                evaluate_transfer(ctx, recipient_key, donor_key, TransferMode.SHORTAGE)
                for donor_key in keys
                if donor_key != recipient_key
            ]
            plan.pairs_evaluated += len(candidates)
            feasible = sorted((c for c in candidates if c.feasible), key=lambda c: (-c.benefit, c.donor_id))
            if not feasible:
                if not record.selected:
                    record.rejected = candidates
                break
            best = feasible[0]
            record.selected.append(best)
            if len(record.selected) == 1:
                record.alternatives = feasible[1:]
                record.rejected = [c for c in candidates if not c.feasible]
            commit_candidate(ctx, best)
            if best.binding_constraint != "recipient_need":
                continue  # need only partly met; try a second donor
            break
        plan.plans.append(record)

    # Wastage prevention: donors with stock projected to expire unused, matched to facilities that can use it.
    for donor_key in keys:
        long_projection = ctx.long_projection(donor_key)
        wasting = {
            outcome.batch_id
            for outcome in long_projection.lots.values()
            if outcome.kind == "ON_HAND" and outcome.wasted >= tp.min_wastage_units_for_rebalance
        }
        if not wasting:
            continue
        candidates = [
            evaluate_transfer(ctx, recipient_key, donor_key, TransferMode.WASTAGE_PREVENTION, batch_filter=wasting)
            for recipient_key in keys
            if recipient_key != donor_key and ctx.demand(recipient_key) > 0
        ]
        plan.pairs_evaluated += len(candidates)
        feasible = sorted((c for c in candidates if c.feasible), key=lambda c: (-c.benefit, c.recipient_id))
        record = RecipientPlan(
            mode=TransferMode.WASTAGE_PREVENTION,
            recipient_key=(feasible[0].recipient_id, medicine_id) if feasible else donor_key,
            risk=ctx.risk(donor_key),
            days_until_stockout=None,
            donor_key=donor_key,
        )
        if feasible:
            best = feasible[0]
            record.selected.append(best)
            record.alternatives = feasible[1:]
            commit_candidate(ctx, best)
        record.rejected = [c for c in candidates if not c.feasible]
        plan.plans.append(record)
    return plan


def plan_network(state: NetworkState) -> RedistributionPlan:
    combined = RedistributionPlan()
    for medicine_id in sorted(state.medicines):
        if len(state.facilities_for_medicine(medicine_id)) < 2:
            continue
        result = plan_medicine(state, medicine_id)
        combined.plans.extend(result.plans)
        combined.pairs_evaluated += result.pairs_evaluated
        combined.recipients_considered += result.recipients_considered
    combined.plans.sort(
        key=lambda plan: (
            0 if plan.mode == TransferMode.SHORTAGE else 1,
            RISK_ORDER.get(plan.risk, 9),
            plan.days_until_stockout if plan.days_until_stockout is not None else 10**6,
        )
    )
    return combined


def recipients_for_batch(state: NetworkState, donor_key: tuple[int, int], batch_id: int) -> list[TransferCandidate]:
    """Expiry intelligence: which facilities could realistically consume this batch before it expires."""
    working = state.medicine_subset(donor_key[1])
    ctx = RedistributionContext(working)
    results = [
        evaluate_transfer(ctx, key, donor_key, TransferMode.WASTAGE_PREVENTION, batch_filter={batch_id})
        for key in sorted(working.series)
        if key != donor_key and ctx.demand(key) > 0
    ]
    return sorted(results, key=lambda c: (not c.feasible, -c.quantity, c.recipient_id))
