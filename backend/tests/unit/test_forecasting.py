from datetime import date

import numpy as np
import pytest

from app.engine.forecasting import ewma, forecast_demand, weighted_moving_average, window_mean
from app.engine.params import ForecastParams
from app.engine.risk import assess_confidence

END = date(2026, 11, 30)
PARAMS = ForecastParams()


def test_constant_series_gives_identical_estimates():
    values = np.full(90, 10.0)
    forecast = forecast_demand(values, END, PARAMS)
    assert forecast.method == "EWMA"
    for value in (forecast.adc_7, forecast.adc_14, forecast.adc_30, forecast.weighted_ma, forecast.ewma):
        assert value == pytest.approx(10.0)
    assert forecast.daily_demand == pytest.approx(10.0)
    assert not [f for f in forecast.flags if f.severity != "info"]


def test_weighted_average_uses_configured_weights():
    values = np.concatenate([np.full(60, 2.0), np.full(16, 4.0), np.full(7, 6.0), np.full(7, 8.0)])
    adc7 = window_mean(values, 7, 0.7)
    adc14 = window_mean(values, 14, 0.7)
    adc30 = window_mean(values, 30, 0.7)
    expected = (0.5 * adc7 + 0.3 * adc14 + 0.2 * adc30) / 1.0
    assert weighted_moving_average(values, PARAMS) == pytest.approx(expected)
    assert adc7 == pytest.approx(8.0)
    assert adc14 == pytest.approx(7.0)


def test_missing_days_are_excluded_not_treated_as_zero_and_flagged():
    values = np.full(90, 6.0)
    values[-10:-2] = np.nan  # 8 missing days in the last 30: coverage 73% ≥ 70%
    forecast = forecast_demand(values, END, PARAMS)
    assert forecast.adc_30 == pytest.approx(6.0)  # zero-filling would have given 4.4
    assert forecast.missing_days_30 == 8
    assert ("MISSING_DATA", "warning") in {(f.code, f.severity) for f in forecast.flags}


def test_window_below_minimum_coverage_is_not_used():
    values = np.full(90, 6.0)
    values[-12:-2] = np.nan  # 10 missing days: coverage 67% < 70%
    forecast = forecast_demand(values, END, PARAMS)
    assert forecast.adc_30 is None
    assert ("MISSING_DATA", "critical") in {(f.code, f.severity) for f in forecast.flags}
    assert forecast.daily_demand == pytest.approx(6.0)


def test_consumption_spike_raises_forecast_and_is_flagged():
    base = np.full(90, 5.0)
    spiked = base.copy()
    spiked[-3:] = 25.0
    calm = forecast_demand(base, END, PARAMS)
    surge = forecast_demand(spiked, END, PARAMS)
    assert surge.daily_demand > calm.daily_demand * 1.5
    assert any(f.code == "DEMAND_SPIKE" for f in surge.flags)


def test_fallbacks_for_short_histories():
    none = forecast_demand(np.full(90, np.nan), END, PARAMS)
    assert none.method == "NO_HISTORY" and none.daily_demand == 0

    few = np.full(90, np.nan)
    few[-5:] = 4.0
    assert forecast_demand(few, END, PARAMS).method == "SIMPLE_MEAN_FALLBACK"

    some = np.full(90, np.nan)
    some[-10:] = 4.0
    limited = forecast_demand(some, END, PARAMS)
    assert limited.method == "WEIGHTED_MA_FALLBACK"
    assert limited.daily_demand == pytest.approx(4.0)


def test_negative_consumption_is_rejected():
    values = np.full(30, 3.0)
    values[5] = -1
    with pytest.raises(ValueError):
        forecast_demand(values, END, PARAMS)


def test_ewma_weights_recent_observations_more():
    values = np.concatenate([np.full(60, 2.0), np.full(30, 10.0)])
    assert ewma(values, 14) > window_mean(values, 90, 0.7)


def test_confidence_is_derived_from_data_quality():
    clean = forecast_demand(np.full(90, 8.0), END, PARAMS)
    assert assess_confidence(clean, method_wape=0.1).level.value == "HIGH"

    gappy_values = np.full(90, 8.0)
    gappy_values[-25:] = np.nan
    gappy = forecast_demand(gappy_values, END, PARAMS)
    assessment = assess_confidence(gappy, method_wape=0.6, overdue_inbound=True)
    assert assessment.level.value == "LOW"
    assert {f["factor"] for f in assessment.factors} >= {"completeness", "model_reliability", "supply_uncertainty"}
