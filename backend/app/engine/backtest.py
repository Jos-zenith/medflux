"""Forecast evaluation on a held-out period of the simulated history.

Each model is fitted on all history before the holdout window and compared with the actual consumption in
the holdout window (the most recent ``holdout_days`` days before the as-of date).

Metrics:
- MAE   = mean |forecast − actual| over observed series-days;
- WAPE  = Σ|forecast − actual| / Σ actual;
- bias  = Σ(forecast − actual) / Σ actual (positive = over-forecast);
- stockout detection precision/recall: for each series, with its current usable stock S taken as the stock
  position at the forecast origin, "predicted stockout" = forecast × holdout_days > S and
  "actual stockout" = actual holdout consumption > S. Stock is known in operation; this isolates how well
  the demand forecast drives the risk call.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.engine.forecasting import model_estimate
from app.engine.params import ForecastMethod, ForecastParams

EVALUATED_METHODS: tuple[ForecastMethod, ...] = ("MA_7", "MA_30", "WEIGHTED_MA", "EWMA")


@dataclass
class MethodScore:
    method: ForecastMethod
    mae: float | None
    wape: float | None
    bias: float | None
    series_evaluated: int

    def to_dict(self) -> dict:
        return {
            "method": self.method,
            "mae": None if self.mae is None else round(self.mae, 4),
            "wape": None if self.wape is None else round(self.wape, 4),
            "bias": None if self.bias is None else round(self.bias, 4),
            "series_evaluated": self.series_evaluated,
        }


@dataclass
class BacktestReport:
    holdout_days: int
    production_method: ForecastMethod
    methods: list[MethodScore]
    detection: dict
    series_wape: dict[tuple[int, int], float] = field(default_factory=dict)

    def score_for(self, method: str) -> MethodScore | None:
        return next((score for score in self.methods if score.method == method), None)

    def to_dict(self) -> dict:
        best = min((m for m in self.methods if m.wape is not None), key=lambda m: m.wape, default=None)
        return {
            "holdout_days": self.holdout_days,
            "production_method": self.production_method,
            "best_method_by_wape": best.method if best else None,
            "methods": [score.to_dict() for score in self.methods],
            "stockout_detection": self.detection,
        }


def run_backtest(
    histories: dict[tuple[int, int], np.ndarray],
    usable_stock: dict[tuple[int, int], int],
    params: ForecastParams,
) -> BacktestReport:
    holdout = params.backtest_holdout_days
    totals = {method: {"abs": 0.0, "signed": 0.0, "actual": 0.0, "points": 0, "series": 0} for method in EVALUATED_METHODS}
    series_wape: dict[tuple[int, int], float] = {}
    tp = fp = fn = tn = 0

    for key, values in histories.items():
        if values is None or len(values) <= holdout + params.min_history_days_for_model:
            continue
        train, test = values[:-holdout], values[-holdout:]
        observed = ~np.isnan(test)
        if observed.sum() == 0 or np.sum(~np.isnan(train)) < params.min_history_days_for_model:
            continue
        actual = test[observed]
        for method in EVALUATED_METHODS:
            estimate = model_estimate(train, method, params)
            if estimate is None:
                continue
            errors = estimate - actual
            bucket = totals[method]
            bucket["abs"] += float(np.abs(errors).sum())
            bucket["signed"] += float(errors.sum())
            bucket["actual"] += float(actual.sum())
            bucket["points"] += int(len(actual))
            bucket["series"] += 1
            if method != params.method:
                continue
            if actual.sum() > 0:
                series_wape[key] = float(np.abs(errors).sum() / actual.sum())
            stock = usable_stock.get(key, 0)
            # Scale observed consumption to the full holdout when some days are missing.
            actual_total = float(actual.sum()) * holdout / len(actual)
            predicted = estimate * holdout > stock
            happened = actual_total > stock
            tp += predicted and happened
            fp += predicted and not happened
            fn += (not predicted) and happened
            tn += (not predicted) and (not happened)

    methods = []
    for method in EVALUATED_METHODS:
        bucket = totals[method]
        has_data = bucket["points"] > 0 and bucket["actual"] > 0
        methods.append(
            MethodScore(
                method=method,
                mae=bucket["abs"] / bucket["points"] if bucket["points"] else None,
                wape=bucket["abs"] / bucket["actual"] if has_data else None,
                bias=bucket["signed"] / bucket["actual"] if has_data else None,
                series_evaluated=bucket["series"],
            )
        )
    detection = {
        "horizon_days": holdout,
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "true_negative": tn,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "method": params.method,
    }
    return BacktestReport(
        holdout_days=holdout,
        production_method=params.method,
        methods=methods,
        detection=detection,
        series_wape=series_wape,
    )
