"""Demand forecasting: rolling averages, weighted 7/14/30-day average, EWMA, data-quality validation.

Input is a daily consumption series ending the day before the as-of date, oldest first, where ``NaN``
marks a day with no consumption record. A missing record is *not* treated as zero consumption: it is
excluded from averages and reported as a data-quality issue.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Literal

import numpy as np

from app.engine.params import ForecastMethod, ForecastParams

Severity = Literal["info", "warning", "critical"]


@dataclass(frozen=True)
class QualityFlag:
    code: str
    severity: Severity
    message: str


@dataclass
class DemandForecast:
    method: str
    daily_demand: float
    adc_7: float | None
    adc_14: float | None
    adc_30: float | None
    adc_lookback: float | None
    weighted_ma: float | None
    ewma: float | None
    trend_per_day: float | None
    trend_applied: float
    observed_days: int
    lookback_days: int
    missing_days_30: int
    last_observed_date: date | None
    volatility_cv: float | None
    spikes: list[dict] = field(default_factory=list)
    flags: list[QualityFlag] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["last_observed_date"] = self.last_observed_date.isoformat() if self.last_observed_date else None
        return data


def _window(values: np.ndarray, days: int) -> np.ndarray:
    return values[-days:] if len(values) >= days else values


def window_mean(values: np.ndarray, days: int, min_coverage: float) -> float | None:
    """Average daily consumption over the last ``days`` observed days, if coverage is sufficient."""
    window = _window(values, days)
    observed = window[~np.isnan(window)]
    if len(window) == 0 or len(observed) / days < min_coverage or len(observed) == 0:
        return None
    return float(observed.mean())


def weighted_moving_average(values: np.ndarray, params: ForecastParams) -> float | None:
    weights = {7: params.weight_7, 14: params.weight_14, 30: params.weight_30}
    total_weight = 0.0
    total = 0.0
    for days, weight in weights.items():
        mean = window_mean(values, days, params.min_window_coverage)
        if mean is not None and weight > 0:
            total += weight * mean
            total_weight += weight
    return total / total_weight if total_weight > 0 else None


def ewma(values: np.ndarray, span: int) -> float | None:
    """Exponentially weighted mean of the observed days (alpha = 2 / (span + 1)), missing days skipped.

    Closed form of pandas ``Series.dropna().ewm(span, adjust=True).mean().iloc[-1]``:
    sum((1 - alpha)^(n-1-i) * x_i) / sum((1 - alpha)^(n-1-i)).
    """
    observed = values[~np.isnan(values)]
    if observed.size == 0:
        return None
    alpha = 2.0 / (span + 1.0)
    weights = (1.0 - alpha) ** np.arange(observed.size - 1, -1, -1)
    return float(np.dot(weights, observed) / weights.sum())


def _spikes(values: np.ndarray, end_date: date, threshold: float, recent_days: int = 14) -> list[dict]:
    observed = values[~np.isnan(values)]
    if len(observed) < 14:
        return []
    median = float(np.median(observed))
    mad = float(np.median(np.abs(observed - median)))
    scale = mad / 0.6745 if mad > 0 else float(np.mean(np.abs(observed - median))) or 1.0
    spikes = []
    start_index = max(0, len(values) - recent_days)
    for index in range(start_index, len(values)):
        value = values[index]
        if math.isnan(value):
            continue
        robust_z = (value - median) / scale
        if robust_z > threshold and value >= 1.5 * max(median, 1.0):
            day = end_date - timedelta(days=len(values) - 1 - index)
            spikes.append({"date": day.isoformat(), "quantity": float(value), "median": median, "robust_z": round(robust_z, 2)})
    return spikes


def _trend_per_day(values: np.ndarray) -> float | None:
    window = _window(values, 30)
    mask = ~np.isnan(window)
    if mask.sum() < 14:
        return None
    x = np.arange(len(window))[mask]
    slope, _ = np.polyfit(x, window[mask], 1)
    return float(slope)


def model_estimate(values: np.ndarray, method: ForecastMethod, params: ForecastParams) -> float | None:
    if method == "EWMA":
        return ewma(values, params.ewma_span_days)
    if method == "WEIGHTED_MA":
        return weighted_moving_average(values, params)
    if method == "MA_7":
        return window_mean(values, 7, params.min_window_coverage)
    if method == "MA_30":
        return window_mean(values, 30, params.min_window_coverage)
    raise ValueError(f"unknown forecast method {method}")


def forecast_demand(values: np.ndarray, end_date: date, params: ForecastParams) -> DemandForecast:
    """Forecast daily demand from a consumption series ending on ``end_date`` (inclusive)."""
    values = np.asarray(values, dtype=float)
    if np.any(values[~np.isnan(values)] < 0):
        raise ValueError("consumption series contains negative quantities")

    observed_mask = ~np.isnan(values)
    observed_days = int(observed_mask.sum())
    last_30 = _window(values, 30)
    missing_30 = int(np.isnan(last_30).sum()) + max(0, 30 - len(last_30))
    last_index = int(np.where(observed_mask)[0][-1]) if observed_days else None
    last_observed = end_date - timedelta(days=len(values) - 1 - last_index) if last_index is not None else None

    adc_7 = window_mean(values, 7, params.min_window_coverage)
    adc_14 = window_mean(values, 14, params.min_window_coverage)
    adc_30 = window_mean(values, 30, params.min_window_coverage)
    adc_lookback = float(values[observed_mask].mean()) if observed_days else None
    wma = weighted_moving_average(values, params)
    ew = ewma(values, params.ewma_span_days)
    trend = _trend_per_day(values)

    flags: list[QualityFlag] = []
    if observed_days == 0:
        method, demand = "NO_HISTORY", 0.0
        flags.append(QualityFlag("NO_HISTORY", "critical", "No consumption history: demand cannot be forecast."))
    elif observed_days < 7:
        method, demand = "SIMPLE_MEAN_FALLBACK", float(adc_lookback or 0.0)
        flags.append(
            QualityFlag("INSUFFICIENT_HISTORY", "critical", f"Only {observed_days} days of history; simple mean used.")
        )
    elif observed_days < params.min_history_days_for_model:
        method = "WEIGHTED_MA_FALLBACK"
        available = [m for m in (adc_7, adc_14, adc_30) if m is not None]
        demand = float(wma if wma is not None else (available[0] if available else adc_lookback or 0.0))
        flags.append(
            QualityFlag(
                "LIMITED_HISTORY",
                "warning",
                f"Only {observed_days} days of history (< {params.min_history_days_for_model}); weighted average used.",
            )
        )
    else:
        estimate = ew if params.method == "EWMA" else model_estimate(values, params.method, params)
        if estimate is None:
            method = "WEIGHTED_MA_FALLBACK"
            estimate = wma if wma is not None else adc_lookback
            flags.append(
                QualityFlag(
                    "MODEL_FALLBACK",
                    "warning",
                    f"{params.method} unavailable for this series (insufficient recent coverage); weighted average used.",
                )
            )
        else:
            method = params.method
        demand = float(estimate or 0.0)

    trend_applied = 0.0
    if params.trend_adjustment and trend is not None and observed_days >= params.min_history_days_for_model:
        trend_applied = trend * params.trend_lookahead_days / 2
        demand = max(0.0, demand + trend_applied)

    if missing_30 >= 10:
        flags.append(
            QualityFlag("MISSING_DATA", "critical", f"{missing_30} of the last 30 days have no consumption record.")
        )
    elif missing_30 >= 3:
        flags.append(
            QualityFlag("MISSING_DATA", "warning", f"{missing_30} of the last 30 days have no consumption record.")
        )
    if last_observed is not None and (end_date - last_observed).days >= 7:
        flags.append(
            QualityFlag("STALE_DATA", "warning", f"No consumption recorded since {last_observed.isoformat()}.")
        )

    spikes = _spikes(values, end_date, params.outlier_robust_z)
    if spikes:
        latest = spikes[-1]
        flags.append(
            QualityFlag(
                "DEMAND_SPIKE",
                "info",
                f"Demand spike on {latest['date']}: {latest['quantity']:.0f} vs typical {latest['median']:.1f} per day.",
            )
        )

    recent = last_30[~np.isnan(last_30)]
    volatility = float(recent.std() / recent.mean()) if len(recent) >= 7 and recent.mean() > 0 else None
    if volatility is not None and volatility > 1.0:
        flags.append(QualityFlag("HIGH_VOLATILITY", "info", f"Daily demand is highly variable (CV {volatility:.2f})."))

    return DemandForecast(
        method=method,
        daily_demand=round(demand, 4),
        adc_7=adc_7,
        adc_14=adc_14,
        adc_30=adc_30,
        adc_lookback=adc_lookback,
        weighted_ma=wma,
        ewma=ew,
        trend_per_day=trend,
        trend_applied=trend_applied,
        observed_days=observed_days,
        lookback_days=len(values),
        missing_days_30=missing_30,
        last_observed_date=last_observed,
        volatility_cv=volatility,
        spikes=spikes,
        flags=flags,
    )
