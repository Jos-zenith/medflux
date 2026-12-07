"""Module D — procurement planning from the projected inventory position.

    InventoryPosition = OnHand + ConfirmedInbound − Reserved − CommittedOutbound − ExpiringUnusable
    TargetStock       = ForecastDemand over (LeadTime + ReviewPeriod) + SafetyStock
    ReorderQty        = max(0, TargetStock − InventoryPosition)

``ExpiringUnusable`` (stock projected to expire unused within the horizon) is an extension of the PRD
formula: counting stock that will be written off as available would understate the requirement.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.engine.network import NetworkState
from app.engine.projection import project_inventory
from app.models.enums import Priority


@dataclass
class ProcurementAssessment:
    facility_id: int
    medicine_id: int
    supplier_id: int
    supplier_name: str
    lead_time_days: int
    review_period_days: int
    horizon_days: int
    daily_demand: float
    forecast_demand: float
    safety_stock: int
    target_stock: float
    on_hand: int
    confirmed_inbound_po: int
    approved_inbound_transfers: int
    reserved_clinical: int
    committed_outbound: int
    expiring_unusable: float
    inventory_position: float
    raw_requirement: float
    recommended_quantity: int
    days_until_stockout: int | None
    priority: Priority | None
    priority_reason: str
    open_orders: list[dict] = field(default_factory=list)
    suppressed_by_inbound: bool = False
    redistribution_offset: int = 0
    redistribution_reference: dict | None = None

    @property
    def net_after_transfer(self) -> int:
        return max(0, self.recommended_quantity - self.redistribution_offset)

    def calculation(self) -> dict:
        return {
            "inventory_position": {
                "formula": "On hand + confirmed inbound − reserved − committed outbound − expiring unusable",
                "on_hand": self.on_hand,
                "confirmed_inbound_po": self.confirmed_inbound_po,
                "approved_inbound_transfers": self.approved_inbound_transfers,
                "reserved_clinical": self.reserved_clinical,
                "committed_outbound": self.committed_outbound,
                "expiring_unusable": round(self.expiring_unusable, 2),
                "value": round(self.inventory_position, 2),
            },
            "target_stock": {
                "formula": "Forecast daily demand × (lead time + review period) + safety stock",
                "daily_demand": round(self.daily_demand, 3),
                "lead_time_days": self.lead_time_days,
                "review_period_days": self.review_period_days,
                "forecast_demand": round(self.forecast_demand, 2),
                "safety_stock": self.safety_stock,
                "value": round(self.target_stock, 2),
            },
            "reorder_quantity": {
                "formula": "max(0, target stock − inventory position), rounded up",
                "raw": round(self.raw_requirement, 2),
                "value": self.recommended_quantity,
            },
            "urgency": {
                "days_until_stockout": self.days_until_stockout,
                "rule": "CRITICAL if projected stockout before lead time; HIGH if before lead time + review period",
                "reason": self.priority_reason,
            },
            "open_orders": self.open_orders,
            "redistribution": {
                "offset_units": self.redistribution_offset,
                "reference": self.redistribution_reference,
                "net_order_if_transfer_approved": self.net_after_transfer,
            },
        }

    def explanation(self, unit: str) -> str:
        if self.recommended_quantity == 0:
            if self.suppressed_by_inbound:
                refs = ", ".join(order["reference"] for order in self.open_orders)
                return f"No new order needed: confirmed inbound supply ({refs}) covers the target stock."
            return "No order needed: inventory position covers demand over lead time and review period plus safety stock."
        parts = [
            f"Order {self.recommended_quantity} {unit}: target stock {self.target_stock:.0f} "
            f"({self.daily_demand:.2f}/day × {self.horizon_days} days + safety stock {self.safety_stock}) exceeds "
            f"the inventory position of {self.inventory_position:.0f}.",
            self.priority_reason,
        ]
        if self.open_orders:
            parts.append(
                "Already accounts for open orders: " + ", ".join(o["reference"] for o in self.open_orders) + "."
            )
        if self.redistribution_offset:
            parts.append(
                f"A recommended transfer could supply {self.redistribution_offset} units first; if it is approved, "
                f"the order can be reduced to {self.net_after_transfer}."
            )
        return " ".join(parts)


def assess_procurement(
    state: NetworkState,
    key: tuple[int, int],
    *,
    redistribution_offset: int = 0,
    redistribution_reference: dict | None = None,
    lead_time_override: int | None = None,
) -> ProcurementAssessment:
    series = state.series[key]
    as_of = state.as_of
    demand = state.demand_for(key)
    lead_time = lead_time_override if lead_time_override is not None else series.lead_time_days
    review = series.review_period_days
    horizon = lead_time + review

    lots = series.lots(as_of, state.params.forecast.assumed_shelf_life_days_for_inbound)
    projection = project_inventory(
        lots, demand, as_of, max(horizon, state.params.forecast.projection_horizon_days), record_points=False
    )
    on_hand = series.physical(as_of)
    reserved = series.reserved_clinical(as_of)
    committed = series.committed_outbound(as_of)
    po_inbound = sum(i.quantity for i in series.inbound if i.ref_type == "PO")
    transfer_inbound = sum(i.quantity for i in series.inbound if i.ref_type in ("TRANSFER", "PROPOSED_TRANSFER"))
    expiring = projection.wasted_between(0, horizon)

    position = on_hand + po_inbound + transfer_inbound - reserved - committed - expiring
    forecast_demand = demand * horizon
    target = forecast_demand + series.safety_stock
    raw = target - position
    quantity = int(math.ceil(raw - 1e-9)) if raw > 0 else 0

    stockout = projection.stockout_day
    if quantity == 0:
        priority, reason = None, "Inventory position is sufficient."
    elif stockout is not None and stockout < lead_time:
        priority = Priority.CRITICAL
        reason = (
            f"Projected stockout in {stockout} day(s) is sooner than the {lead_time}-day supplier lead time: "
            "an order alone cannot prevent a shortage — expedite and use redistribution."
        )
    elif stockout is not None and stockout < horizon:
        priority = Priority.HIGH
        reason = f"Projected stockout in {stockout} days falls within lead time + review period ({horizon} days)."
    else:
        priority = Priority.MEDIUM
        reason = "Replenishment needed to restore target stock by the next review."

    open_orders = [
        {"reference": item.label, "quantity": item.quantity, "eta": item.eta.isoformat(), "overdue": item.overdue}
        for item in series.inbound
        if item.ref_type == "PO"
    ]
    suppressed = quantity == 0 and po_inbound > 0 and (raw + po_inbound) > 0

    return ProcurementAssessment(
        facility_id=key[0],
        medicine_id=key[1],
        supplier_id=series.supplier_id,
        supplier_name=series.supplier_name,
        lead_time_days=lead_time,
        review_period_days=review,
        horizon_days=horizon,
        daily_demand=demand,
        forecast_demand=forecast_demand,
        safety_stock=series.safety_stock,
        target_stock=target,
        on_hand=on_hand,
        confirmed_inbound_po=po_inbound,
        approved_inbound_transfers=transfer_inbound,
        reserved_clinical=reserved,
        committed_outbound=committed,
        expiring_unusable=expiring,
        inventory_position=position,
        raw_requirement=raw,
        recommended_quantity=quantity,
        days_until_stockout=stockout,
        priority=priority,
        priority_reason=reason,
        open_orders=open_orders,
        suppressed_by_inbound=suppressed,
        redistribution_offset=min(redistribution_offset, quantity),
        redistribution_reference=redistribution_reference,
    )
