"""Stockout forecasting service: runs Module A over the network and stores forecast snapshots."""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.engine.backtest import BacktestReport, run_backtest
from app.engine.forecasting import forecast_demand
from app.engine.network import NetworkState
from app.engine.stockout import StockoutAssessment, assess_stockout, quick_surplus
from app.models import ForecastRun, ForecastSnapshot
from app.services.audit import record_audit
from app.services.state_loader import load_network_state

MODEL_VERSION = "1.0.0"
TRAJECTORY_DAYS = 45


def compute_assessments(state: NetworkState) -> tuple[dict[tuple[int, int], StockoutAssessment], BacktestReport]:
    """Forecast every series, backtest the models, and assess stockout risk. Mutates ``state.demand``."""
    params = state.params.forecast
    histories = {key: series.history for key, series in state.series.items()}
    usable = {key: series.usable(state.as_of) for key, series in state.series.items()}
    backtest = run_backtest(histories, usable, params)
    state.series_wape = dict(backtest.series_wape)

    forecasts = {key: forecast_demand(series.history, state.history_end, params) for key, series in state.series.items()}
    state.demand = {key: forecast.daily_demand for key, forecast in forecasts.items()}

    donors_by_medicine: dict[int, set[int]] = defaultdict(set)
    for key in state.series:
        if quick_surplus(state, key) > 0:
            donors_by_medicine[key[1]].add(key[0])

    assessments = {
        key: assess_stockout(state, key, forecasts[key], len(donors_by_medicine[key[1]] - {key[0]}))
        for key in sorted(state.series)
    }
    return assessments, backtest


def _snapshot_row(run_id: int, state: NetworkState, assessment: StockoutAssessment) -> dict:
    projection = assessment.projection
    trajectory = [
        {
            "date": point.day.isoformat(),
            "closing": round(point.closing, 2),
            "unmet": round(point.unmet, 2),
            "received": round(point.received, 2),
            "expired": round(point.expired, 2),
        }
        for point in projection.points[:TRAJECTORY_DAYS]
    ]
    forecast = assessment.forecast
    calculation = {
        **assessment.calculation,
        "backtest_wape": state.series_wape.get((assessment.facility_id, assessment.medicine_id)),
        "confidence": assessment.confidence.to_dict(),
        "recommended_action": assessment.recommended_action,
        "below_safety_stock": assessment.below_safety_stock,
        "trajectory": trajectory,
    }
    return {
        "run_id": run_id,
        "facility_id": assessment.facility_id,
        "medicine_id": assessment.medicine_id,
        "as_of_date": state.as_of,
        "method": forecast.method,
        "forecast_daily_demand": assessment.daily_demand,
        "physical_stock": assessment.physical_usable_batches,
        "reserved_stock": assessment.reserved_clinical + assessment.committed_outbound,
        "usable_stock": assessment.usable,
        "safety_stock": assessment.safety_stock,
        "days_of_cover": assessment.cover_days if assessment.cover_days is not None else assessment.dos_on_hand,
        "projected_stockout_date": assessment.stockout_date,
        "days_until_stockout": assessment.days_until_stockout,
        "risk_level": assessment.risk,
        "confidence": assessment.confidence.level,
        "data_quality": {
            "flags": [{"code": f.code, "severity": f.severity, "message": f.message} for f in assessment.flags],
            "observed_days": forecast.observed_days,
            "lookback_days": forecast.lookback_days,
            "missing_days_30": forecast.missing_days_30,
            "last_observed_date": forecast.last_observed_date.isoformat() if forecast.last_observed_date else None,
            "volatility_cv": forecast.volatility_cv,
            "spikes": forecast.spikes,
        },
        "calculation": calculation,
    }


def run_forecasts(db: Session, *, user_id: int | None, trigger: str) -> ForecastRun:
    started = time.perf_counter()
    state = load_network_state(db)
    assessments, backtest = compute_assessments(state)

    risk_counts = Counter(a.risk.value for a in assessments.values())
    confidence_counts = Counter(a.confidence.level.value for a in assessments.values())
    quality_issues = sum(1 for a in assessments.values() if any(f.severity != "info" for f in a.flags))
    summary = {
        "risk_counts": dict(risk_counts),
        "confidence_counts": dict(confidence_counts),
        "series_with_quality_issues": quality_issues,
        "below_safety_stock": sum(1 for a in assessments.values() if a.below_safety_stock),
        "unmet_demand_30d_units": round(sum(a.projection.unmet_between(0, 30) for a in assessments.values()), 1),
        "backtest": backtest.to_dict(),
        "history_window": {
            "start": (state.history_end - timedelta(days=state.params.forecast.lookback_days - 1)).isoformat(),
            "end": state.history_end.isoformat(),
        },
    }
    run = ForecastRun(
        as_of_date=state.as_of,
        model_version=f"{MODEL_VERSION}/{state.params.forecast.method}",
        method=state.params.forecast.method,
        parameters={
            "forecast": state.params.forecast.model_dump(),
            "risk": state.params.risk.model_dump(),
        },
        series_count=len(assessments),
        duration_ms=0,
        summary=summary,
        trigger=trigger,
        triggered_by=user_id,
    )
    db.add(run)
    db.flush()
    rows = [_snapshot_row(run.id, state, assessment) for assessment in assessments.values()]
    if rows:
        db.execute(insert(ForecastSnapshot), rows)
    run.duration_ms = int((time.perf_counter() - started) * 1000)
    record_audit(
        db,
        user_id=user_id,
        action="FORECAST_RUN",
        entity_type="forecast_run",
        entity_id=run.id,
        details={"trigger": trigger, "series": len(rows), "risk_counts": dict(risk_counts), "duration_ms": run.duration_ms},
    )
    return run
