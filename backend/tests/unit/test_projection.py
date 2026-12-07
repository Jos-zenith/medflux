from datetime import timedelta

import pytest

from app.engine.projection import Lot, project_inventory
from tests.unit.builders import AS_OF


def lot(lot_id: str, quantity: float, expires_in: int, arrives_in: int = 0, kind: str = "ON_HAND") -> Lot:
    return Lot(lot_id, quantity, AS_OF + timedelta(days=expires_in), AS_OF + timedelta(days=arrives_in), kind)


def test_prd_example_five_units_at_1_25_per_day_gives_four_days_of_cover():
    projection = project_inventory([lot("a", 5, 300)], 1.25, AS_OF, 30)
    assert projection.cover_days == pytest.approx(4.0)
    assert projection.stockout_day == 4
    assert projection.stockout_date == AS_OF + timedelta(days=4)


def test_fractional_cover_matches_usable_over_demand():
    projection = project_inventory([lot("a", 48, 300)], 14, AS_OF, 30)
    assert projection.cover_days == pytest.approx(48 / 14)
    assert projection.stockout_day == 3


def test_fefo_consumes_earliest_expiry_first():
    projection = project_inventory([lot("late", 50, 200), lot("early", 30, 100)], 5, AS_OF, 10)
    assert projection.lots["early"].consumed == pytest.approx(30)
    assert projection.lots["late"].consumed == pytest.approx(20)


def test_stock_expiring_before_consumption_is_wasted():
    projection = project_inventory([lot("batch", 100, 10)], 5, AS_OF, 30)
    outcome = projection.lots["batch"]
    assert outcome.consumed == pytest.approx(50)  # usable on days 0..9
    assert outcome.wasted == pytest.approx(50)
    assert projection.stockout_day == 10


def test_inbound_supply_delays_stockout():
    without = project_inventory([lot("a", 20, 300)], 5, AS_OF, 30)
    with_inbound = project_inventory([lot("a", 20, 300), lot("po", 50, 400, arrives_in=3, kind="INBOUND_PO")], 5, AS_OF, 30)
    assert without.stockout_day == 4
    assert with_inbound.stockout_day == 14
    assert with_inbound.points[3].received == pytest.approx(50)


def test_inbound_lot_expiring_before_arrival_is_wasted_not_received():
    projection = project_inventory([lot("po", 40, 5, arrives_in=8, kind="INBOUND_PO")], 1, AS_OF, 20)
    assert projection.lots["po"].wasted == pytest.approx(40)
    assert all(point.received == 0 for point in projection.points)


def test_zero_demand_never_stocks_out():
    projection = project_inventory([lot("a", 10, 15)], 0, AS_OF, 30)
    assert projection.stockout_day is None
    assert projection.cover_days is None
    assert projection.lots["a"].wasted == pytest.approx(10)


def test_no_stock_and_demand_stocks_out_on_day_zero():
    projection = project_inventory([], 3, AS_OF, 10)
    assert projection.stockout_day == 0
    assert projection.total_unmet == pytest.approx(30)
    assert len(projection.points) == 10


def test_min_closing_and_unmet_windows():
    projection = project_inventory([lot("a", 20, 300)], 5, AS_OF, 10)
    assert projection.min_closing(0, 3) == pytest.approx(5)
    assert projection.unmet_between(0, 10) == pytest.approx(30)
