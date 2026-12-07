"""Module E: the LLM may only rephrase; the numeric guard rejects any rewrite that changes the numbers.

The Anthropic client is replaced by a stub, so these tests make no network calls.
"""

from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.engine.explanation import plural_unit, render_brief
from app.services import decision_intelligence as di


def decision_input() -> dict:
    return {
        "facility": {"id": 1, "name": "Facility A"},
        "medicine": {"id": 7, "name": "Ceftriaxone 1 g Powder for injection", "unit": "vial", "unit_cost": 1.1},
        "stockout": {
            "risk": "CRITICAL", "days_until_stockout": 2, "stockout_date": "2026-12-03", "daily_demand": 14.43,
            "usable": 40, "physical": 40, "reserved": 0, "committed": 0, "safety_stock": 30, "method": "EWMA",
            "adc_7": 15.0, "adc_30": 13.9, "dos_on_hand": 2.77, "inbound": [], "flags": [], "lead_time_days": 14,
        },
        "transfer": {
            "donor_name": "Facility B", "recipient_name": "Facility A", "quantity": 261, "donor_surplus": 472,
            "recipient_need": 261, "expiry_safe": 620, "logistics_cap": 2000, "donor_protection_days": 21,
            "checks_passed": ["Recipient need"], "arrival_date": "2026-12-03", "transit_days": 2,
            "transport_cost": 98.18,
            "recipient_before": {"risk": "CRITICAL", "window_days": 16, "unmet_demand_window": 191.0},
            "recipient_after": {"risk": "LOW", "window_days": 16, "unmet_demand_window": 0.0},
            "donor_min_stock_after": 242, "donor_safety_stock": 30, "wastage_avoided": 129,
            "unavoidable_shortfall": 0, "improvement": 400.5,
        },
        "transfer_role": "RECIPIENT",
        "procurement": {
            "quantity": 334, "priority": "CRITICAL", "lead_time_days": 14, "net_after_transfer": 73,
            "target_stock": 400, "inventory_position": 66,
        },
        "expiry": {},
        "network": {},
        "confidence": {"level": "HIGH", "score": 0.9, "factors": []},
        "counterfactual": [],
    }


def faithful_rewrite(brief: dict) -> dict:
    return {
        "headline": "Urgent: Ceftriaxone running out at Facility A",
        "situation": "Facility A will run out of Ceftriaxone on 2026-12-03, in 2 days.",
        "risk_statement": "Critical risk. The 14-day supplier lead time is longer than the time left.",
        "opportunity": "Facility B has 472 spare vials above its safety stock.",
        "recommended_action": "Approve moving 261 vials from Facility B, and order 334 vials (73 if the transfer goes ahead).",
        "expected_outcome": "Unmet demand over 16 days falls from 191 to 0 vials.",
        "plain_summary": "Approve the 261-vial transfer now; it needs sign-off by authorised staff.",
    }


def stub_client(text: str, stop_reason: str = "end_turn", recorder: dict | None = None):
    def create(**request):
        if recorder is not None:
            recorder.update(request)
        return SimpleNamespace(
            stop_reason=stop_reason,
            model=request["model"],
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        )

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


@pytest.fixture
def narration_enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_narration_enabled", True)
    monkeypatch.setattr(settings, "llm_model", "claude-opus-5-5")
    yield settings


def test_deterministic_brief_passes_its_own_guard():
    data = decision_input()
    brief = render_brief(data)
    own = {
        "headline": brief["headline"], "situation": brief["situation"], "risk_statement": brief["risk"]["statement"],
        "opportunity": brief["opportunity"], "recommended_action": brief["recommended_action"],
        "expected_outcome": brief["expected_outcome"], "plain_summary": brief["situation"],
    }
    assert di.guard_narration(own, brief, data) == []


def test_guard_accepts_faithful_rewrite():
    data = decision_input()
    brief = render_brief(data)
    assert di.guard_narration(faithful_rewrite(brief), brief, data) == []


@pytest.mark.parametrize(
    "field_name, text, expected",
    [
        ("recommended_action", "Approve moving 300 vials from Facility B and order 334 vials.", "300"),
        ("expected_outcome", "Unmet demand falls by 95%.", "95"),
        ("situation", "Ceftriaxone runs out on 2026-12-05.", "2026-12-05"),
        ("recommended_action", "Approve the transfer from Facility B and order 334 vials.", "261 is missing"),
    ],
)
def test_guard_rejects_changed_or_invented_numbers(field_name, text, expected):
    data = decision_input()
    brief = render_brief(data)
    rewrite = faithful_rewrite(brief)
    rewrite[field_name] = text
    violations = di.guard_narration(rewrite, brief, data)
    assert any(expected in v for v in violations), violations


def test_narration_disabled_by_default():
    data = decision_input()
    result = di.narrate_brief(render_brief(data), data)
    assert result.status == "DISABLED"
    assert not result.accepted


def test_narration_accepted_and_request_shape(narration_enabled, monkeypatch):
    import json

    data = decision_input()
    brief = render_brief(data)
    sent: dict = {}
    monkeypatch.setattr(di, "_client", lambda: stub_client(json.dumps(faithful_rewrite(brief)), recorder=sent))
    result = di.narrate_brief(brief, data)
    assert result.status == "ACCEPTED", result.violations
    assert result.fields["recommended_action"].startswith("Approve moving 261")
    # Structured JSON output, low effort, refusal fallback enabled for this model.
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["effort"] == "low"
    assert sent["fallbacks"] == "default"
    # The model sees only the rendered brief, never the raw engine input.
    payload = json.loads(sent["messages"][0]["content"])
    assert set(payload) >= {"situation", "recommended_action", "supporting_calculations"}
    assert "transfer" not in payload


def test_narration_rejected_by_guard(narration_enabled, monkeypatch):
    import json

    data = decision_input()
    brief = render_brief(data)
    tampered = faithful_rewrite(brief) | {"recommended_action": "Approve moving 500 vials and order 334 vials."}
    monkeypatch.setattr(di, "_client", lambda: stub_client(json.dumps(tampered)))
    result = di.narrate_brief(brief, data)
    assert result.status == "REJECTED_BY_GUARD"
    assert result.to_dict()["proposed_fields"]["recommended_action"].startswith("Approve moving 500")


def test_narration_refusal_and_bad_json_fall_back(narration_enabled, monkeypatch):
    data = decision_input()
    brief = render_brief(data)
    monkeypatch.setattr(di, "_client", lambda: stub_client("", stop_reason="refusal"))
    assert di.narrate_brief(brief, data).status == "REFUSED"
    monkeypatch.setattr(di, "_client", lambda: stub_client("not json"))
    result = di.narrate_brief(brief, data)
    assert result.status == "ERROR" and "JSON" in result.error


def test_plural_units():
    assert plural_unit("vial", 2) == "vials"
    assert plural_unit("vial", 1) == "vial"
    assert plural_unit("pack (24)", 3) == "packs (24)"
    assert plural_unit("vial (10 mL)", 0) == "vials (10 mL)"
