"""Module A — predictive stockout assessment for one facility-medicine series."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.engine.forecasting import DemandForecast, QualityFlag
from app.engine.network import NetworkState
from app.engine.projection import EPSILON, Projection, project_inventory
from app.engine.risk import ConfidenceAssessment, assess_confidence, classify_stockout_risk
from app.models.enums import RiskLevel


@dataclass
class StockoutAssessment:
    facility_id: int
    medicine_id: int
    forecast: DemandForecast
    daily_demand: float
    physical_total: int
    expired_quantity: int
    physical_usable_batches: int
    reserved_clinical: int
    committed_outbound: int
    usable: int
    safety_stock: int
    lead_time_days: int
    inbound: list[dict]
    dos_on_hand: float | None
    projection: Projection
    days_until_stockout: int | None
    stockout_date: date | None
    cover_days: float | None
    risk: RiskLevel
    below_safety_stock: bool
    confidence: ConfidenceAssessment
    flags: list[QualityFlag]
    recommended_action: str
    calculation: dict


def recommended_action(
    risk: RiskLevel, days_until_stockout: int | None, lead_time_days: int, donors_with_surplus: int, no_history: bool
) -> str:
    if no_history:
        return "Verify consumption recording for this medicine; demand cannot be forecast without history."
    network = (
        f" {donors_with_surplus} facilit{'y holds' if donors_with_surplus == 1 else 'ies hold'} stock above "
        "their own requirement — run the redistribution engine."
        if donors_with_surplus
        else " No facility currently holds surplus; procurement is the primary option."
    )
    if risk == RiskLevel.CRITICAL:
        lead = (
            f" A new order ({lead_time_days}-day lead time) cannot arrive before the projected stockout."
            if days_until_stockout is not None and lead_time_days > days_until_stockout
            else " Expedite procurement in parallel."
        )
        return "Initiate an inter-facility transfer before the projected stockout." + lead + network
    if risk == RiskLevel.HIGH:
        return "Evaluate a redistribution proposal and raise a purchase order this week." + network
    if risk == RiskLevel.MEDIUM:
        return "Monitor closely and include in the next procurement review."
    return "No action required; stock cover is above the risk horizon."


def assess_stockout(
    state: NetworkState, key: tuple[int, int], forecast: DemandForecast, donors_with_surplus: int = 0
) -> StockoutAssessment:
    params = state.params
    series = state.series[key]
    as_of = state.as_of
    demand = series.demand_override if series.demand_override is not None else forecast.daily_demand

    lots = series.lots(as_of, params.forecast.assumed_shelf_life_days_for_inbound)
    projection = project_inventory(lots, demand, as_of, params.forecast.projection_horizon_days)
    risk = classify_stockout_risk(projection.stockout_day, params.risk)

    physical_usable_batches = series.physical(as_of)
    expired = series.expired_quantity(as_of)
    reserved = series.reserved_clinical(as_of)
    committed = series.committed_outbound(as_of)
    usable = series.usable(as_of)
    dos = usable / demand if demand > EPSILON else None
    inbound = [
        {
            "type": item.ref_type,
            "reference": item.label,
            "quantity": item.quantity,
            "eta": max(item.eta, as_of).isoformat(),
            "overdue": item.overdue,
            "original_eta": item.original_eta.isoformat() if item.original_eta else None,
        }
        for item in sorted(series.inbound, key=lambda i: i.eta)
    ]
    flags = list(forecast.flags)
    for item in series.inbound:
        if item.overdue:
            flags.append(
                QualityFlag(
                    "OVERDUE_INBOUND",
                    "warning",
                    f"{item.label} was due {item.original_eta.isoformat() if item.original_eta else '?'}; "
                    f"assumed arrival {item.eta.isoformat()}.",
                )
            )
    if expired:
        flags.append(QualityFlag("EXPIRED_STOCK", "warning", f"{expired} units are expired and excluded from usable stock."))

    confidence = assess_confidence(
        forecast, method_wape=state.series_wape.get(key), overdue_inbound=series.has_overdue_inbound()
    )
    horizon = params.forecast.projection_horizon_days
    calculation = {
        "average_daily_consumption": {
            "adc_7": forecast.adc_7,
            "adc_14": forecast.adc_14,
            "adc_30": forecast.adc_30,
            "adc_lookback": forecast.adc_lookback,
            "weighted_ma": forecast.weighted_ma,
            "weighted_ma_formula": (
                f"({params.forecast.weight_7}·ADC7 + {params.forecast.weight_14}·ADC14 + "
                f"{params.forecast.weight_30}·ADC30) / Σweights over windows with ≥"
                f"{params.forecast.min_window_coverage:.0%} coverage"
            ),
            "ewma": forecast.ewma,
            "ewma_span_days": params.forecast.ewma_span_days,
        },
        "forecast": {
            "method": forecast.method,
            "daily_demand": demand,
            "override": series.demand_override is not None,
            "trend_per_day": forecast.trend_per_day,
            "trend_applied": forecast.trend_applied,
        },
        "usable_stock": {
            "formula": "usable = physical (non-expired) − clinical reservations − committed outbound transfers",
            "physical_non_expired": physical_usable_batches,
            "expired_excluded": expired,
            "reserved_clinical": reserved,
            "committed_outbound": committed,
            "value": usable,
        },
        "days_of_stock_cover": {
            "formula": "DOS = usable stock ÷ forecast daily demand",
            "value": dos,
        },
        "projection": {
            "description": (
                "Day-by-day FEFO projection including confirmed inbound supply and batch expiry; "
                "stockout = first day with unmet demand."
            ),
            "horizon_days": horizon,
            "inbound": inbound,
            "stockout_day_index": projection.stockout_day,
            "stockout_date": projection.stockout_date.isoformat() if projection.stockout_date else None,
            "cover_days": projection.cover_days,
            "unmet_demand_30d": projection.unmet_between(0, 30),
            "expiry_wastage_30d": projection.wasted_between(0, 30),
        },
        "risk_rule": (
            f"CRITICAL ≤ {params.risk.critical_max_days} d, HIGH ≤ {params.risk.high_max_days} d, "
            f"MEDIUM ≤ {params.risk.medium_max_days} d, otherwise LOW (days until projected stockout)"
        ),
        "safety_stock": series.safety_stock,
        "lead_time_days": series.lead_time_days,
    }
    return StockoutAssessment(
        facility_id=key[0],
        medicine_id=key[1],
        forecast=forecast,
        daily_demand=demand,
        physical_total=physical_usable_batches + expired,
        expired_quantity=expired,
        physical_usable_batches=physical_usable_batches,
        reserved_clinical=reserved,
        committed_outbound=committed,
        usable=usable,
        safety_stock=series.safety_stock,
        lead_time_days=series.lead_time_days,
        inbound=inbound,
        dos_on_hand=dos,
        projection=projection,
        days_until_stockout=projection.stockout_day,
        stockout_date=projection.stockout_date,
        cover_days=projection.cover_days,
        risk=risk,
        below_safety_stock=usable < series.safety_stock,
        confidence=confidence,
        flags=flags,
        recommended_action=recommended_action(
            risk, projection.stockout_day, series.lead_time_days, donors_with_surplus, forecast.method == "NO_HISTORY"
        ),
        calculation=calculation,
    )


def quick_surplus(state: NetworkState, key: tuple[int, int]) -> float:
    """Cheap upper bound on transferable surplus, used only to hint at network options."""
    series = state.series[key]
    demand = state.demand_for(key)
    protection = max(state.params.transfer.donor_min_protection_days, series.lead_time_days + series.review_period_days)
    return series.usable(state.as_of) - series.safety_stock - demand * protection
