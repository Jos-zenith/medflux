"""Module E — deterministic decision briefs rendered from structured engine outputs.

The brief never computes quantities itself: every number comes from the structured ``decision_input``
assembled by the decision-intelligence service from the forecasting, expiry, redistribution and
procurement engines. An optional LLM may later rephrase the narrative fields, but only if it introduces
no number that is absent from this input (see services/decision_intelligence.py).
"""

from __future__ import annotations

DISCLAIMER = (
    "Simulated data. Decision support only — no stock moves until authorised personnel approve and "
    "record the action."
)


def fmt(value: float | int | None, decimals: int = 0) -> str:
    if value is None:
        return "—"
    if decimals == 0:
        return f"{round(value):,}"
    return f"{value:,.{decimals}f}"


def plural_unit(unit: str, value: float | int | None) -> str:
    """'vial' → 'vials', 'pack (24)' → 'packs (24)'; singular for exactly one unit."""
    if value is not None and round(value) == 1:
        return unit
    head, _, rest = unit.partition(" ")
    if head.endswith("s"):
        return unit
    return f"{head}s" + (f" {rest}" if rest else "")


def _q(value: float | int | None, unit: str) -> str:
    return f"{fmt(value)} {plural_unit(unit, value)}"


def _days(value: float | int | None) -> str:
    if value is None:
        return "beyond the projection horizon"
    rounded = round(value, 1)
    return f"{fmt(rounded, 1) if rounded % 1 else fmt(rounded)} day{'s' if rounded != 1 else ''}"


def render_brief(data: dict) -> dict:
    facility = data["facility"]["name"]
    medicine = data["medicine"]["name"]
    unit = data["medicine"]["unit"]
    stock = data["stockout"]
    transfer = data.get("transfer")
    role = data.get("transfer_role")
    procurement = data.get("procurement")
    expiry = data.get("expiry") or {}
    risk = stock["risk"]

    # Situation ---------------------------------------------------------------------------------
    if stock["days_until_stockout"] is not None:
        situation = (
            f"{facility} is projected to run out of {medicine} on {stock['stockout_date']} "
            f"(in {_days(stock['days_until_stockout'])}), based on forecast demand of "
            f"{fmt(stock['daily_demand'], 2)} {unit}/day against {fmt(stock['usable'])} usable "
            f"{plural_unit(unit, stock['usable'])}."
        )
    else:
        situation = (
            f"{facility} holds {_q(stock['usable'], unit)} of usable {medicine} against forecast demand of "
            f"{fmt(stock['daily_demand'], 2)}/day; no stockout is projected within the horizon."
        )
    if expiry.get("potential_surplus_units"):
        situation += (
            f" {_q(expiry['potential_surplus_units'], unit)} here are projected to expire before use "
            f"(value {fmt(expiry['value_at_risk'], 2)})."
        )

    # Evidence ----------------------------------------------------------------------------------
    evidence = [
        f"Forecast method {stock['method']}: {fmt(stock['daily_demand'], 2)} {unit}/day "
        f"(7-day average {fmt(stock.get('adc_7'), 2)}, 30-day average {fmt(stock.get('adc_30'), 2)}).",
        f"Usable stock {fmt(stock['usable'])} = physical {fmt(stock['physical'])} − reserved "
        f"{fmt(stock['reserved'])} − committed {fmt(stock['committed'])}; safety stock {fmt(stock['safety_stock'])}.",
    ]
    if stock.get("dos_on_hand") is not None:
        evidence.append(f"Days of stock cover on hand: {fmt(stock['dos_on_hand'], 1)}.")
    for inbound in stock.get("inbound", []):
        evidence.append(
            f"Inbound {inbound['type'].lower()} {inbound['reference']}: {_q(inbound['quantity'], unit)} expected "
            f"{inbound['eta']}{' (overdue — revised)' if inbound.get('overdue') else ''}."
        )
    for flag in stock.get("flags", []):
        if flag["severity"] in ("warning", "critical"):
            evidence.append(f"Data quality: {flag['message']}")

    # Risk --------------------------------------------------------------------------------------
    risk_statement = {
        "CRITICAL": "Critical — stockout expected within the critical window; immediate action required.",
        "HIGH": "High — stockout expected within a week; act before the next review.",
        "MEDIUM": "Medium — stockout possible within two weeks; monitor and plan replenishment.",
        "LOW": "Low — stock cover extends beyond the risk horizon.",
    }[risk]
    if stock["lead_time_days"] and stock["days_until_stockout"] is not None and stock["lead_time_days"] > stock["days_until_stockout"]:
        risk_statement += (
            f" Supplier lead time ({stock['lead_time_days']} days) exceeds the time to stockout, so procurement alone "
            "cannot close the gap."
        )

    # Opportunity, action, outcome ---------------------------------------------------------------
    supporting: list[dict] = [
        {"label": "Forecast daily demand", "formula": stock["method"], "value": fmt(stock["daily_demand"], 2)},
        {"label": "Usable stock", "formula": "physical − reserved − committed", "value": fmt(stock["usable"])},
        {
            "label": "Days of stock cover",
            "formula": "usable ÷ daily demand",
            "value": fmt(stock.get("dos_on_hand"), 1),
        },
        {
            "label": "Projected stockout",
            "formula": "FEFO projection incl. inbound & expiry",
            "value": stock["stockout_date"] or "none in horizon",
        },
    ]

    requires_approval = False
    approver_roles: list[str] = []
    if transfer and role == "RECIPIENT":
        donor = transfer["donor_name"]
        before = transfer["recipient_before"]
        after = transfer["recipient_after"]
        opportunity = (
            f"{donor} holds {_q(transfer['donor_surplus'], unit)} above its own safety stock and "
            f"{transfer['donor_protection_days']}-day demand protection. The engine verified a transfer of "
            f"{_q(transfer['quantity'], unit)} against every constraint: {', '.join(transfer['checks_passed'])}."
        )
        action = (
            f"Approve a transfer of {_q(transfer['quantity'], unit)} of {medicine} from {donor} to {facility} "
            f"(arrives {transfer['arrival_date']}, {transfer['transit_days']}-day transit, transport cost "
            f"{fmt(transfer['transport_cost'], 2)})."
        )
        outcome = (
            f"{facility}: risk {before['risk']} → {after['risk']}; unmet demand over {before['window_days']} days "
            f"{fmt(before['unmet_demand_window'])} → {_q(after['unmet_demand_window'], unit)}. "
            f"{donor}: minimum projected stock {fmt(transfer['donor_min_stock_after'])} stays at or above safety "
            f"stock {fmt(transfer['donor_safety_stock'])}."
        )
        if transfer.get("wastage_avoided"):
            outcome += f" Network expiry wastage reduced by {_q(transfer['wastage_avoided'], unit)}."
        if transfer.get("unavoidable_shortfall"):
            outcome += (
                f" {_q(transfer['unavoidable_shortfall'], unit)} of demand falls before the transfer can arrive."
            )
        supporting.append(
            {
                "label": "Transfer quantity",
                "formula": "min(donor surplus, recipient need, expiry-safe, logistics cap)",
                "value": (
                    f"min({fmt(transfer['donor_surplus'])}, {fmt(transfer['recipient_need'])}, "
                    f"{fmt(transfer['expiry_safe'])}, {fmt(transfer['logistics_cap'])}) = {fmt(transfer['quantity'])}"
                ),
            }
        )
        supporting.append(
            {
                "label": "Objective improvement",
                "formula": "J(do nothing) − J(transfer)",
                "value": fmt(transfer["improvement"], 2),
            }
        )
        requires_approval = True
        approver_roles = ["Administrator", "Inventory manager (if enabled)"]
    elif transfer and role == "DONOR":
        recipient = transfer["recipient_name"]
        opportunity = (
            f"{facility} can release {_q(transfer['quantity'], unit)} to {recipient} without falling below its safety "
            f"stock of {fmt(transfer['donor_safety_stock'])}."
        )
        action = f"Review the proposed transfer of {_q(transfer['quantity'], unit)} to {recipient}."
        outcome = (
            f"Minimum projected stock at {facility} after release: {fmt(transfer['donor_min_stock_after'])} "
            f"(safety stock {fmt(transfer['donor_safety_stock'])})."
        )
        if transfer.get("wastage_avoided"):
            outcome += f" Avoids an estimated {_q(transfer['wastage_avoided'], unit)} of expiry wastage."
        requires_approval = True
        approver_roles = ["Administrator", "Inventory manager (if enabled)"]
    else:
        network = data.get("network", {})
        donors = network.get("donors_with_surplus") or []
        trigger = network.get("trigger_risk_levels") or ["CRITICAL", "HIGH"]
        if donors and risk not in trigger:
            opportunity = (
                f"{len(donors)} {'facility holds' if len(donors) == 1 else 'facilities hold'} surplus "
                f"({', '.join(donors)}). Redistribution is proposed at {' or '.join(trigger)} risk, so no transfer "
                f"is proposed at {risk}; the counterfactual below shows what one would change."
            )
        elif donors:
            opportunity = (
                f"{len(donors)} {'facility appears' if len(donors) == 1 else 'facilities appear'} to hold surplus, "
                "but no transfer passed all constraints (see rejected donors in the evidence)."
            )
        elif risk in ("CRITICAL", "HIGH"):
            opportunity = "No facility in the network holds transferable surplus of this medicine."
        else:
            opportunity = "No redistribution needed at current risk."
        action = "No transfer recommended."
        outcome = "Position unchanged unless procurement is raised."

    if procurement and procurement["quantity"] > 0:
        action += (
            f" Raise a purchase order for {_q(procurement['quantity'], unit)} "
            f"({procurement['priority']} order priority, {procurement['lead_time_days']}-day lead time)."
        )
        if procurement.get("priority_reason"):
            action += f" Order priority: {procurement['priority_reason']}"
        if procurement.get("net_after_transfer") is not None and procurement["net_after_transfer"] < procurement["quantity"]:
            action += f" If the transfer is approved, the order can drop to {fmt(procurement['net_after_transfer'])}."
        supporting.append(
            {
                "label": "Reorder quantity",
                "formula": "max(0, target stock − inventory position)",
                "value": f"max(0, {fmt(procurement['target_stock'])} − {fmt(procurement['inventory_position'])}) = "
                f"{fmt(procurement['quantity'])}",
            }
        )
        requires_approval = True
        if "Procurement officer" not in approver_roles:
            approver_roles.append("Procurement officer")
    elif risk == "LOW" and not transfer:
        action = "No action required."

    counterfactual = []
    for scenario in data.get("counterfactual", []):
        counterfactual.append(
            {
                "scenario": scenario["label"],
                "unmet_demand_units": scenario.get("unmet_demand_units"),
                "risk": scenario.get("risk"),
                "projected_wastage_units": scenario.get("projected_wastage_units"),
            }
        )

    headline = {
        "CRITICAL": f"Action required: {medicine} at {facility}",
        "HIGH": f"Act this week: {medicine} at {facility}",
        "MEDIUM": f"Monitor: {medicine} at {facility}",
        "LOW": f"Stable: {medicine} at {facility}",
    }[risk]
    if role == "DONOR":
        headline = f"Release surplus: {medicine} from {facility}"

    return {
        "headline": headline,
        "situation": situation,
        "evidence": evidence,
        "risk": {"level": risk, "statement": risk_statement},
        "opportunity": opportunity,
        "recommended_action": action,
        "expected_outcome": outcome,
        "supporting_calculations": supporting,
        "approval": {
            "requires_approval": requires_approval,
            "approver_roles": approver_roles,
            "statement": (
                "Requires approval by authorised personnel before any stock is reserved or moved."
                if requires_approval
                else "No approval needed."
            ),
        },
        "confidence": data["confidence"],
        "counterfactual": counterfactual,
        "disclaimer": DISCLAIMER,
    }
