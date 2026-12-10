"""Compliance layer: legal-entity ownership decides whether stock may move between two facilities.

The rules are pure functions (``app.engine.compliance``); the last tests prove the redistribution engine
applies them before it sizes, scores or proposes any quantity.
"""

from dataclasses import replace

from app.engine.compliance import (
    REASON_BLOCKED,
    REASON_SAME,
    REASON_UNVERIFIED,
    PatientNeed,
    assess_legality,
    legality_mode,
)
from app.engine.redistribution import RedistributionContext, evaluate_transfer, plan_medicine
from app.models.enums import LegalityMode, TransferMode
from tests.unit.builders import (
    FACILITY_A,
    FACILITY_B,
    FACILITY_PRIVATE,
    FACILITY_UNOWNED,
    batch,
    network,
    prd_example,
    series,
)

# --- The three modes -----------------------------------------------------------------------------


def test_same_legal_entity_allows_routine_rebalancing():
    verdict = assess_legality(FACILITY_B, FACILITY_A)
    assert verdict.mode is LegalityMode.SAME_ENTITY
    assert verdict.permits_transfer
    assert verdict.reason == REASON_SAME
    assert "Test Health Network" in verdict.detail
    # Entity names and licence numbers are surfaced for the evidence screen.
    assert "DL-A" in verdict.detail and "DL-B" in verdict.detail


def test_different_legal_entity_without_a_request_is_blocked():
    verdict = assess_legality(FACILITY_PRIVATE, FACILITY_A)
    assert verdict.mode is LegalityMode.CROSS_ENTITY_BLOCKED
    assert not verdict.permits_transfer
    assert verdict.reason == REASON_BLOCKED == "Different legal entity: routine rebalancing not permitted"
    assert verdict.donor_entity == "Private Hospital Trust" and verdict.recipient_entity == "Test Health Network"
    assert "procurement" in verdict.detail  # points to what to do instead


def test_blocking_is_symmetric():
    assert legality_mode(FACILITY_A, FACILITY_PRIVATE) is LegalityMode.CROSS_ENTITY_BLOCKED
    assert legality_mode(FACILITY_PRIVATE, FACILITY_A) is LegalityMode.CROSS_ENTITY_BLOCKED


def test_open_patient_request_for_the_recipient_makes_a_cross_entity_pair_patient_mode():
    request = PatientNeed(request_id=7, facility_id=FACILITY_A.id, medicine_id=1, quantity=6)
    verdict = assess_legality(FACILITY_PRIVATE, FACILITY_A, [request], medicine_id=1)
    assert verdict.mode is LegalityMode.CROSS_ENTITY_PATIENT
    assert verdict.patient_request_id == 7 and verdict.quantity_cap == 6
    # Recognised, but not yet executable: there is no request workflow behind it, so nothing may move.
    assert not verdict.permits_transfer


def test_patient_request_must_match_recipient_and_medicine():
    other_facility = PatientNeed(1, facility_id=FACILITY_PRIVATE.id, medicine_id=1, quantity=6)  # donor's own patient
    other_medicine = PatientNeed(2, facility_id=FACILITY_A.id, medicine_id=2, quantity=6)
    verdict = assess_legality(FACILITY_PRIVATE, FACILITY_A, [other_facility, other_medicine], medicine_id=1)
    assert verdict.mode is LegalityMode.CROSS_ENTITY_BLOCKED


def test_a_request_does_not_change_same_entity_pairs():
    request = PatientNeed(1, facility_id=FACILITY_A.id, medicine_id=1, quantity=6)
    assert legality_mode(FACILITY_B, FACILITY_A, [request], medicine_id=1) is LegalityMode.SAME_ENTITY


# --- Fail closed ---------------------------------------------------------------------------------


def test_unrecorded_ownership_is_never_treated_as_the_same_owner():
    for donor, recipient in ((FACILITY_UNOWNED, FACILITY_A), (FACILITY_A, FACILITY_UNOWNED)):
        verdict = assess_legality(donor, recipient)
        assert verdict.mode is LegalityMode.CROSS_ENTITY_BLOCKED
        assert verdict.reason == REASON_UNVERIFIED
        assert FACILITY_UNOWNED.name in verdict.detail


def test_two_facilities_that_both_lack_an_entity_are_not_assumed_to_share_one():
    other_unowned = replace(FACILITY_UNOWNED, id=9, code="FAC-V", name="Facility Unowned Two")
    assert legality_mode(FACILITY_UNOWNED, other_unowned) is LegalityMode.CROSS_ENTITY_BLOCKED


def test_verdict_serialises_for_the_evidence_screen():
    data = assess_legality(FACILITY_PRIVATE, FACILITY_A).to_dict()
    assert data["mode"] == "CROSS_ENTITY_BLOCKED" and data["permits_transfer"] is False
    assert data["donor_entity"] == "Private Hospital Trust"


# --- The redistribution engine applies the rule before any quantity search ------------------------


def _with_private_donor():
    """PRD example (A short, B has surplus), plus a private facility holding plenty of stock near A."""
    state = prd_example()
    state.series[(5, 1)] = series(5, 1, [batch(50, 900, 300)], safety_stock=20)
    state.demand[(5, 1)] = 2.0
    return state


def test_same_entity_transfer_shows_legality_as_the_first_passed_check():
    ctx = RedistributionContext(prd_example())
    candidate = evaluate_transfer(ctx, (1, 1), (2, 1))
    assert candidate.feasible, candidate.rejection_reasons
    first = candidate.checks[0]
    assert first.code == "TRANSFER_LEGALITY" and first.passed
    assert "Same legal entity" in first.detail
    assert candidate.legality.mode is LegalityMode.SAME_ENTITY
    # Legality does not alter the quantity logic.
    assert candidate.quantity == 18 and candidate.binding_constraint == "recipient_need"


def test_cross_entity_transfer_is_rejected_before_any_quantity_is_searched():
    ctx = RedistributionContext(_with_private_donor())
    candidate = evaluate_transfer(ctx, (1, 1), (5, 1))
    assert not candidate.feasible
    assert candidate.rejection_reasons == [REASON_BLOCKED]
    assert [c.code for c in candidate.checks] == ["TRANSFER_LEGALITY"]
    assert not candidate.checks[0].passed
    # Nothing was sized, allocated or scored for a transfer that cannot legally happen.
    assert candidate.quantity == 0 and candidate.allocations == [] and candidate.components == {}
    assert candidate.objective is None and candidate.transport is None
    assert candidate.summary()["legality_mode"] == "CROSS_ENTITY_BLOCKED"


def test_explicit_quantity_cannot_override_the_legality_block():
    ctx = RedistributionContext(_with_private_donor())
    candidate = evaluate_transfer(ctx, (1, 1), (5, 1), requested_quantity=10)
    assert not candidate.feasible and candidate.quantity == 0


def test_blocked_donor_is_skipped_even_when_it_is_the_best_logistically():
    state = _with_private_donor()
    plan = plan_medicine(state, 1)
    shortage = next(p for p in plan.plans if p.mode == TransferMode.SHORTAGE)
    assert [c.donor_id for c in shortage.selected] == [2], "only the same-entity donor may be selected"
    blocked = next(c for c in shortage.rejected if c.donor_id == 5)
    assert blocked.rejection_reasons == [REASON_BLOCKED]


def test_wastage_prevention_cannot_send_expiring_stock_to_another_entity():
    state = prd_example()
    state.series[(5, 1)] = series(5, 1, [batch(50, 5, 300)], safety_stock=3)
    state.demand[(5, 1)] = 3.0
    ctx = RedistributionContext(state)
    candidate = evaluate_transfer(ctx, (5, 1), (2, 1), TransferMode.WASTAGE_PREVENTION, batch_filter={20})
    assert not candidate.feasible and candidate.rejection_reasons == [REASON_BLOCKED]


def test_unowned_facility_cannot_donate_or_receive():
    state = prd_example()
    state.series[(6, 1)] = series(6, 1, [batch(60, 900, 300)], safety_stock=20)
    state.demand[(6, 1)] = 2.0
    ctx = RedistributionContext(state)
    as_donor = evaluate_transfer(ctx, (1, 1), (6, 1))
    assert not as_donor.feasible and as_donor.rejection_reasons == [REASON_UNVERIFIED]
    as_recipient = evaluate_transfer(ctx, (6, 1), (2, 1))
    assert not as_recipient.feasible and as_recipient.rejection_reasons == [REASON_UNVERIFIED]


def test_network_state_copies_keep_patient_requests():
    state = network([series(1, 1, [batch(10, 5, 300)], safety_stock=3)], {(1, 1): 1.0})
    state.patient_needs.append(PatientNeed(1, 1, 1, 4))
    assert state.medicine_subset(1).patient_needs == state.patient_needs
