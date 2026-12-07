from dataclasses import replace

import pytest

from app.engine.redistribution import RedistributionContext, evaluate_transfer, max_feasible, plan_medicine
from app.models.enums import TransferMode
from tests.unit.builders import MEDICINE_COLD, MEDICINE_X, batch, network, prd_example, series


def test_max_feasible_binary_search():
    assert max_feasible(lambda q: q <= 37, 100) == 37
    assert max_feasible(lambda q: True, 100) == 100
    assert max_feasible(lambda q: q < 0, 100) == 0


def test_prd_example_transfer_quantity_is_min_of_all_limits():
    ctx = RedistributionContext(prd_example())
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))

    assert candidate.feasible, candidate.rejection_reasons
    assert candidate.transport.transit_days == 2
    # Donor: 100 − q − 2/day × 21 days ≥ safety stock 20  →  q ≤ 38
    assert candidate.components["donor_surplus"] == 38
    # Recipient: unmet days 4..15 (12 × 1.25 = 15) + safety stock 3
    assert candidate.components["recipient_need"] == 18
    # Recipient consumes the expiring batch from day 2 until (expiry 25 − 3-day buffer): 20 days × 1.25
    assert candidate.components["expiry_safe"] == 25
    assert candidate.quantity == 18
    assert candidate.binding_constraint == "recipient_need"
    # The batch the donor would partly waste is sent first (FEFO among eligible batches).
    assert [a.batch_id for a in candidate.allocations] == [20]


def test_prd_example_closed_loop_effect():
    ctx = RedistributionContext(prd_example())
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))
    recipient, donor = candidate.recipient_impact, candidate.donor_impact
    assert recipient["before"]["risk"] == "HIGH"
    assert recipient["before"]["unmet_demand_window"] == pytest.approx(15)
    assert recipient["after"]["unmet_demand_window"] == 0
    assert donor["after"]["min_stock_window"] >= donor["after"]["safety_stock"]
    # Donor wastage falls from 30 to 12 units because 18 of the expiring batch are used at the recipient.
    assert donor["projected_wastage_before"] == pytest.approx(30)
    assert donor["projected_wastage_after"] == pytest.approx(12)
    assert candidate.objective["improvement"] > 0


def test_transfer_breaching_donor_safety_stock_is_rejected():
    ctx = RedistributionContext(prd_example())
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1), requested_quantity=60)
    assert not candidate.feasible
    failed = {check.code for check in candidate.checks if not check.passed}
    assert "DONOR_SAFETY_STOCK" in failed


def test_batch_expiring_before_it_can_be_used_is_excluded():
    a = series(1, 1, [batch(10, 5, 300)], safety_stock=3)
    b = series(2, 1, [batch(20, 300, 6), batch(21, 40, 400)], safety_stock=10)
    ctx = RedistributionContext(network([a, b], {(1, 1): 1.25, (2, 1): 1.0}))
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))
    assert any("B-20" in reason for reason in candidate.excluded_batches)
    assert all(allocation.batch_id != 20 for allocation in candidate.allocations)


def test_expired_batches_are_never_transferable():
    a = series(1, 1, [batch(10, 5, 300)], safety_stock=3)
    b = series(2, 1, [batch(20, 500, -1)], safety_stock=10)
    ctx = RedistributionContext(network([a, b], {(1, 1): 1.25, (2, 1): 1.0}))
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))
    assert not candidate.feasible
    assert any("expired" in reason for reason in candidate.excluded_batches)


def test_refrigerated_medicine_requires_cold_chain_at_both_ends():
    # Facility C has no cold chain.
    c = series(3, 2, [batch(30, 2, 200)], safety_stock=2)
    b = series(2, 2, [batch(31, 400, 300)], safety_stock=20)
    ctx = RedistributionContext(network([c, b], {(3, 2): 3.0, (2, 2): 2.0}))
    candidate = evaluate_transfer(ctx, (3, 2), (2, 2))
    assert not candidate.feasible
    storage = next(check for check in candidate.checks if check.code == "STORAGE_COMPATIBLE")
    assert not storage.passed
    assert MEDICINE_COLD.storage.value == "REFRIGERATED"


def test_distant_facility_fails_transit_constraint():
    far = series(4, 1, [batch(40, 1, 300)], safety_stock=2)
    b = series(2, 1, [batch(41, 900, 300)], safety_stock=20)
    ctx = RedistributionContext(network([far, b], {(4, 1): 2.0, (2, 1): 2.0}))
    candidate = evaluate_transfer(ctx, (4, 1), (2, 1))
    assert not candidate.feasible
    assert not next(c for c in candidate.checks if c.code == "TRANSIT_TIME").passed


def test_recipient_with_sufficient_inbound_needs_no_transfer():
    from datetime import timedelta

    from app.engine.network import InboundSupply
    from tests.unit.builders import AS_OF

    a = series(
        1, 1, [batch(10, 5, 300)], safety_stock=3,
        inbound=[InboundSupply("PO", "1", "PO-1", 200, AS_OF + timedelta(days=1))],
    )
    b = series(2, 1, [batch(20, 80, 25), batch(21, 20, 400)], safety_stock=20)
    ctx = RedistributionContext(network([a, b], {(1, 1): 1.25, (2, 1): 2.0}))
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))
    assert not candidate.feasible
    assert candidate.components["recipient_need"] == 0


def test_network_plan_selects_best_donor_and_reports_rejections():
    a = series(1, 1, [batch(10, 5, 300)], safety_stock=3)
    b = series(2, 1, [batch(20, 80, 25), batch(21, 20, 400)], safety_stock=20)
    far = series(4, 1, [batch(40, 900, 300)], safety_stock=20)
    state = network([a, b, far], {(1, 1): 1.25, (2, 1): 2.0, (4, 1): 2.0})
    plan = plan_medicine(state, 1)
    shortage = [p for p in plan.plans if p.mode == TransferMode.SHORTAGE]
    assert len(shortage) == 1
    assert shortage[0].selected[0].donor_id == 2
    assert any(c.donor_id == 4 and not c.feasible for c in shortage[0].rejected)
    # Planning works on a copy: the original state is untouched.
    assert state.series[(2, 1)].batches[0].committed_transfer == 0


def test_wastage_prevention_moves_expiring_surplus_to_a_facility_that_can_use_it():
    state = prd_example()
    state.medicines[1] = replace(MEDICINE_X, unit_cost=12.0)
    c = series(3, 1, [batch(30, 100, 300)], safety_stock=10)
    state.series[(3, 1)] = c
    state.demand[(3, 1)] = 3.0
    ctx = RedistributionContext(state)
    candidate = evaluate_transfer(ctx, (3, 1), (2, 1), TransferMode.WASTAGE_PREVENTION, batch_filter={20})
    assert candidate.feasible, candidate.rejection_reasons
    assert candidate.quantity == 30
    assert candidate.donor_impact["projected_wastage_after"] == pytest.approx(0)
