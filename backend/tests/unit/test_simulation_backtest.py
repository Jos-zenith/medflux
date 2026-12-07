import copy

import numpy as np
import pytest

from app.engine.backtest import run_backtest
from app.engine.params import ForecastParams
from app.engine.simulation import SimulationOverrides, run_what_if, set_usable_stock
from tests.unit.builders import AS_OF, batch, prd_example, series


def test_simulation_compares_scenarios_without_mutating_state():
    state = prd_example()
    before = copy.deepcopy(state.series)
    result = run_what_if(state, 1, 1, None, SimulationOverrides())

    keys = [s["key"] for s in result["scenarios"]]
    assert keys == ["DO_NOTHING", "REDISTRIBUTE", "PROCURE", "COMBINED"]
    assert result["donor_id"] == 2 and result["donor_auto_selected"]
    scenarios = {s["key"]: s for s in result["scenarios"]}
    assert scenarios["REDISTRIBUTE"]["transfer"]["quantity"] == 18
    assert scenarios["REDISTRIBUTE"]["recipient"]["unmet_demand_units"] < scenarios["DO_NOTHING"]["recipient"]["unmet_demand_units"]
    # Procurement alone arrives after the 14-day lead time: shortage days remain.
    assert scenarios["PROCURE"]["recipient"]["days_short"] > 0
    assert result["simulated"] is True
    assert state.series == before


def test_simulation_responds_to_demand_and_lead_time_changes():
    state = prd_example()
    base = run_what_if(state, 1, 1, 2, SimulationOverrides())
    surge = run_what_if(state, 1, 1, 2, SimulationOverrides(recipient_demand_multiplier=2.0, supplier_lead_time_days=3))
    base_b = next(s for s in base["scenarios"] if s["key"] == "REDISTRIBUTE")
    surge_b = next(s for s in surge["scenarios"] if s["key"] == "REDISTRIBUTE")
    assert surge_b["transfer"]["components"]["recipient_need"] > base_b["transfer"]["components"]["recipient_need"]
    surge_c = next(s for s in surge["scenarios"] if s["key"] == "PROCURE")
    assert surge_c["procurement"]["lead_time_days"] == 3


def test_simulated_transfer_quantity_is_validated_against_constraints():
    result = run_what_if(prd_example(), 1, 1, 2, SimulationOverrides(transfer_quantity=60))
    transfer = next(s for s in result["scenarios"] if s["key"] == "REDISTRIBUTE")["transfer"]
    assert not transfer["feasible"]
    failed = {check["code"] for check in transfer["checks"] if not check["passed"]}
    assert "DONOR_SAFETY_STOCK" in failed


def test_set_usable_stock_preserves_expiry_profile():
    s = series(1, 1, [batch(1, 60, 30), batch(2, 40, 300)], safety_stock=0)
    set_usable_stock(s, 50, AS_OF)
    assert s.usable(AS_OF) == 50
    assert [b.quantity for b in s.batches] == [30, 20]


def test_backtest_scores_models_and_detection():
    rng = np.random.default_rng(1)
    histories = {(i, 1): rng.poisson(10, 90).astype(float) for i in range(20)}
    usable = {(i, 1): (60 if i < 10 else 400) for i in range(20)}
    report = run_backtest(histories, usable, ForecastParams())
    ewma = report.score_for("EWMA")
    assert ewma.series_evaluated == 20
    assert ewma.wape == pytest.approx(0.25, abs=0.1)  # Poisson(10) noise ≈ 25% WAPE
    assert report.detection["recall"] == 1.0
    assert report.detection["precision"] == 1.0
    assert len(report.series_wape) == 20
