from datetime import timedelta

import pytest

from app.engine.expiry import assess_series_expiry
from app.engine.network import InboundSupply
from app.engine.procurement import assess_procurement
from app.models.enums import ExpiryRisk, Priority
from tests.unit.builders import AS_OF, batch, network, prd_example, series


def test_batch_expiry_uses_fefo_and_forecast_demand():
    assessments = {a.batch_id: a for a in assess_series_expiry(prd_example(), (2, 1))}
    expiring = assessments[20]
    assert expiring.days_to_expiry == 25
    assert expiring.status == ExpiryRisk.HIGH
    assert expiring.fefo_rank == 1
    assert expiring.expected_consumption == pytest.approx(50)
    assert expiring.potential_surplus == pytest.approx(30)
    assert expiring.value_at_risk == pytest.approx(60)
    assert assessments[21].potential_surplus == pytest.approx(0)


def test_expired_batch_is_full_write_off():
    state = network([series(1, 1, [batch(1, 40, 0)], safety_stock=1)], {(1, 1): 5.0})
    assessment = assess_series_expiry(state, (1, 1))[0]
    assert assessment.status == ExpiryRisk.EXPIRED
    assert assessment.potential_surplus == 40
    assert assessment.expected_consumption == 0


def test_reserved_units_count_as_expected_consumption():
    state = network([series(1, 1, [batch(1, 50, 5, reserved_clinical=20)], safety_stock=1)], {(1, 1): 2.0})
    assessment = assess_series_expiry(state, (1, 1))[0]
    assert assessment.expected_consumption == pytest.approx(20 + 10)
    assert assessment.potential_surplus == pytest.approx(20)


def _procurement_state(on_hand=50, inbound=None, reserved=0, committed=0):
    s = series(
        1, 1, [batch(1, on_hand, 400, reserved_clinical=reserved, committed_transfer=committed)],
        safety_stock=20, lead_time=10, review=7, inbound=inbound,
    )
    return network([s], {(1, 1): 5.0})


def test_reorder_quantity_formula():
    result = assess_procurement(_procurement_state(), (1, 1))
    # Target = 5/day × (10 + 7) + 20 = 105; position = 50  →  order 55
    assert result.target_stock == pytest.approx(105)
    assert result.inventory_position == pytest.approx(50)
    assert result.recommended_quantity == 55
    assert result.priority == Priority.HIGH  # stockout on day 10, within lead time + review


def test_inbound_purchase_order_reduces_or_suppresses_recommendation():
    po = InboundSupply("PO", "7", "PO-7", 60, AS_OF + timedelta(days=5))
    result = assess_procurement(_procurement_state(inbound=[po]), (1, 1))
    assert result.recommended_quantity == 0
    assert result.suppressed_by_inbound
    assert "PO-7" in result.explanation("pack")


def test_lead_time_longer_than_cover_is_critical():
    result = assess_procurement(_procurement_state(on_hand=10), (1, 1))
    assert result.days_until_stockout == 2
    assert result.priority == Priority.CRITICAL


def test_reservations_and_commitments_reduce_position():
    result = assess_procurement(_procurement_state(reserved=10, committed=5), (1, 1))
    assert result.inventory_position == pytest.approx(35)
    assert result.recommended_quantity == 70


def test_stock_expiring_unused_within_horizon_is_excluded_from_position():
    s = series(1, 1, [batch(1, 100, 5), batch(2, 10, 400)], safety_stock=0, lead_time=10, review=7)
    result = assess_procurement(network([s], {(1, 1): 2.0}), (1, 1))
    # 10 of batch 1 consumed before day 5; 90 expire unused within the 17-day horizon.
    assert result.expiring_unusable == pytest.approx(90)
    assert result.inventory_position == pytest.approx(20)
