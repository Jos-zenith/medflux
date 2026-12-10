"""Decision intelligence service (Module E): evidence-backed decision briefs.

Every brief is assembled from the deterministic engines (forecast → stockout → expiry → redistribution →
procurement → what-if counterfactuals) and rendered by ``engine.explanation.render_brief``. The numbers
in a brief are always the engines' numbers.

An LLM may optionally *rephrase* the narrative fields. It receives only the finished deterministic brief,
never the database, and its output passes a numeric guard: if it contains any number or date that does not
appear in the brief it was given, or drops a recommended quantity, it is discarded and the deterministic
wording is kept. The LLM cannot change quantities, risk levels, confidence or approval requirements, which
are copied from the deterministic brief.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BusinessRuleViolation, NotFoundError
from app.engine.expiry import assess_series_expiry
from app.engine.explanation import fmt, render_brief
from app.engine.network import NetworkState
from app.engine.procurement import assess_procurement
from app.engine.redistribution import RedistributionContext, TransferCandidate, evaluate_transfer, plan_medicine
from app.engine.simulation import SimulationOverrides, run_what_if
from app.engine.stockout import StockoutAssessment, quick_surplus
from app.models import DecisionBrief, ForecastRun, Recommendation, User
from app.models.enums import BriefGenerator, Confidence, ExpiryRisk, RecommendationType, RiskLevel, TransferMode
from app.services.audit import record_audit
from app.services.forecasting import compute_assessments, run_forecasts
from app.services.state_loader import latest_forecast_run, load_network_state

log = logging.getLogger("medflux.decisions")

NARRATIVE_FIELDS = ("headline", "situation", "risk_statement", "opportunity", "recommended_action", "expected_outcome")


# ---------------------------------------------------------------------------------------------------
# Structured decision input
# ---------------------------------------------------------------------------------------------------


def _transfer_block(candidate: TransferCandidate, state: NetworkState) -> dict:
    components = candidate.components
    objective = candidate.objective or {}
    wastage = objective.get("W_wastage_units", {"before": 0.0, "after": 0.0})
    return {
        "mode": candidate.mode.value,
        "donor_id": candidate.donor_id,
        "donor_name": state.facilities[candidate.donor_id].name,
        "recipient_id": candidate.recipient_id,
        "recipient_name": state.facilities[candidate.recipient_id].name,
        "quantity": candidate.quantity,
        "donor_surplus": components.get("donor_surplus"),
        "recipient_need": components.get("recipient_need"),
        "expiry_safe": components.get("expiry_safe"),
        "logistics_cap": components.get("logistics_cap"),
        "donor_protection_days": components.get("donor_protection_days"),
        "binding_constraint": candidate.binding_constraint,
        "checks_passed": [check.label for check in candidate.checks if check.passed],
        "checks": [asdict(check) for check in candidate.checks],
        "allocations": [allocation.to_dict() for allocation in candidate.allocations],
        "arrival_date": candidate.arrival_date.isoformat() if candidate.arrival_date else None,
        "transit_days": candidate.transport.transit_days if candidate.transport else None,
        "transport_cost": round(candidate.transport.cost, 2) if candidate.transport else None,
        "recipient_before": candidate.recipient_impact["before"],
        "recipient_after": candidate.recipient_impact["after"],
        "donor_min_stock_after": candidate.donor_impact["after"]["min_stock_window"],
        "donor_safety_stock": candidate.donor_impact["after"]["safety_stock"],
        "wastage_avoided": round(max(0.0, wastage["before"] - wastage["after"]), 2),
        "unavoidable_shortfall": round(candidate.unavoidable_shortfall_units, 2),
        "improvement": objective.get("improvement"),
        "objective": objective,
    }


def _stockout_block(assessment: StockoutAssessment) -> dict:
    forecast = assessment.forecast
    return {
        "risk": assessment.risk.value,
        "days_until_stockout": assessment.days_until_stockout,
        "stockout_date": assessment.stockout_date.isoformat() if assessment.stockout_date else None,
        "cover_days": assessment.cover_days,
        "daily_demand": assessment.daily_demand,
        "usable": assessment.usable,
        "physical": assessment.physical_usable_batches,
        "expired_excluded": assessment.expired_quantity,
        "reserved": assessment.reserved_clinical,
        "committed": assessment.committed_outbound,
        "safety_stock": assessment.safety_stock,
        "below_safety_stock": assessment.below_safety_stock,
        "method": forecast.method,
        "adc_7": forecast.adc_7,
        "adc_14": forecast.adc_14,
        "adc_30": forecast.adc_30,
        "ewma": forecast.ewma,
        "dos_on_hand": assessment.dos_on_hand,
        "inbound": assessment.inbound,
        "flags": [{"code": f.code, "severity": f.severity, "message": f.message} for f in assessment.flags],
        "lead_time_days": assessment.lead_time_days,
        "unmet_demand_30d": round(assessment.projection.unmet_between(0, 30), 2),
        "engine_recommended_action": assessment.recommended_action,
    }


def _rejected_donors(state: NetworkState, plan, recipient_key: tuple[int, int], *, exclude_donor_id: int | None = None) -> list[dict]:
    """Donors the engine ruled out for this recipient, legal exclusions first.

    Recorded whether or not another donor was selected, so a brief can show that a facility under a different
    legal owner was excluded rather than leaving it silently absent. Ownership is a hard rule, not a cost
    judgement, which is why those rejections lead the list.
    """
    for recipient_plan in plan.plans:
        if recipient_plan.recipient_key != recipient_key:
            continue
        rejected = [c for c in recipient_plan.rejected if c.donor_id != exclude_donor_id]
        ordered = sorted(rejected, key=lambda c: c.legality.permits_transfer if c.legality is not None else True)
        return [
            {
                "facility_name": state.facilities[c.donor_id].name,
                "reasons": c.rejection_reasons[:3],
                "legality_mode": c.legality.mode.value if c.legality else None,
                "legality_detail": c.legality.detail if c.legality and not c.legality.permits_transfer else None,
            }
            for c in ordered[:5]
        ]
    return []


def _select_transfer(
    state: NetworkState, key: tuple[int, int], recommendation: Recommendation | None
) -> tuple[TransferCandidate | None, str | None, dict]:
    """The transfer this brief is about, re-verified against current state, plus network context."""
    facility_id, medicine_id = key
    notes: dict = {}
    if recommendation is not None and recommendation.type == RecommendationType.TRANSFER:
        evidence = recommendation.evidence or {}
        mode = TransferMode(evidence.get("mode", TransferMode.SHORTAGE.value))
        batches = {a["batch_id"] for a in evidence.get("candidate", {}).get("allocations", [])} or None
        recipient_key = (recommendation.facility_id, medicine_id)
        donor_key = (recommendation.source_facility_id, medicine_id)
        if recipient_key not in state.series or donor_key not in state.series:
            notes["revalidation_failed"] = ["One of the facilities no longer stocks this medicine."]
            return None, None, notes
        candidate = evaluate_transfer(
            RedistributionContext(state), recipient_key, donor_key, mode,
            requested_quantity=recommendation.quantity, batch_filter=batches,
        )
        role = "RECIPIENT" if facility_id == recommendation.facility_id else "DONOR"
        if not candidate.feasible:
            notes["revalidation_failed"] = candidate.rejection_reasons or ["Constraints no longer satisfied."]
            return None, None, notes
        if role == "RECIPIENT":
            notes["rejected_donors"] = _rejected_donors(
                state, plan_medicine(state, medicine_id), recipient_key, exclude_donor_id=recommendation.source_facility_id
            )
        return candidate, role, notes

    plan = plan_medicine(state, medicine_id)
    notes["rejected_donors"] = _rejected_donors(state, plan, key)
    for _, candidate in plan.selected:
        if candidate.recipient_id == facility_id:
            return candidate, "RECIPIENT", notes
    for _, candidate in plan.selected:
        if candidate.donor_id == facility_id:
            return candidate, "DONOR", notes
    return None, None, notes


def build_decision_input(
    db: Session, *, facility_id: int, medicine_id: int, recommendation: Recommendation | None = None
) -> dict:
    """Run every engine for one facility-medicine and collect the structured, JSON-safe decision input."""
    state = load_network_state(db, medicine_ids={medicine_id})
    key = (facility_id, medicine_id)
    if key not in state.series:
        raise NotFoundError("This facility does not stock this medicine (no stock policy).")
    assessments, _ = compute_assessments(state)
    assessment = assessments[key]
    facility = state.facilities[facility_id]
    medicine = state.medicines[medicine_id]

    candidate, role, notes = _select_transfer(state, key, recommendation)
    transfer = _transfer_block(candidate, state) if candidate else None

    offset = candidate.quantity if candidate is not None and role == "RECIPIENT" else 0
    procurement_assessment = assess_procurement(state, key, redistribution_offset=offset)
    procurement = {
        "quantity": procurement_assessment.recommended_quantity,
        "priority": procurement_assessment.priority.value if procurement_assessment.priority else None,
        "priority_reason": procurement_assessment.priority_reason,
        "lead_time_days": procurement_assessment.lead_time_days,
        "supplier_name": procurement_assessment.supplier_name,
        "net_after_transfer": procurement_assessment.net_after_transfer if offset else None,
        "target_stock": procurement_assessment.target_stock,
        "inventory_position": procurement_assessment.inventory_position,
        "open_orders": procurement_assessment.open_orders,
        "suppressed_by_inbound": procurement_assessment.suppressed_by_inbound,
        "calculation": procurement_assessment.calculation(),
    }

    batches = assess_series_expiry(state, key)
    at_risk = [b for b in batches if b.status not in (ExpiryRisk.NORMAL,) and b.potential_surplus > 0]
    expiry = {
        "potential_surplus_units": round(sum(b.potential_surplus for b in batches), 2),
        "value_at_risk": round(sum(b.value_at_risk for b in batches), 2),
        "batches_at_risk": [b.to_dict() for b in at_risk],
    }

    network = {
        "trigger_risk_levels": list(state.params.transfer.trigger_risk_levels),
        "donors_with_surplus": sorted(
            state.facilities[other[0]].name
            for other in state.series
            if other != key and quick_surplus(state, other) > 0
        ),
        **notes,
    }

    counterfactual: list[dict] = []
    if role != "DONOR" and assessment.daily_demand > 0 and assessment.risk != RiskLevel.LOW:
        try:
            what_if = run_what_if(
                state, facility_id, medicine_id,
                candidate.donor_id if candidate is not None and role == "RECIPIENT" else None,
                SimulationOverrides(),
            )
        except ValueError:
            what_if = None
        if what_if:
            counterfactual = [
                {
                    "key": s["key"],
                    "label": s["label"],
                    "unmet_demand_units": s["recipient"]["unmet_demand_units"],
                    "risk": s["recipient"]["risk"],
                    "projected_wastage_units": s["recipient"]["projected_wastage_units"],
                    "horizon_days": what_if["horizon_days"],
                }
                for s in what_if["scenarios"]
                if not s.get("unavailable")
            ]

    return {
        "as_of": state.as_of.isoformat(),
        "facility": {"id": facility.id, "name": facility.name, "code": facility.code},
        "medicine": {"id": medicine.id, "name": medicine.name, "unit": medicine.unit, "unit_cost": medicine.unit_cost},
        "stockout": _stockout_block(assessment),
        "calculation": assessment.calculation,
        "transfer": transfer,
        "transfer_role": role,
        "procurement": procurement,
        "expiry": expiry,
        "network": network,
        "confidence": assessment.confidence.to_dict(),
        "counterfactual": counterfactual,
        "simulated_data": True,
    }


# ---------------------------------------------------------------------------------------------------
# Optional LLM narration with a numeric guard
# ---------------------------------------------------------------------------------------------------

_NUMBER = re.compile(r"\d{4}-\d{2}-\d{2}|\d+(?:,\d{3})*(?:\.\d+)?")

# Models for which the Messages API offers server-side refusal fallbacks.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}

NARRATION_SYSTEM_PROMPT = """\
You reword decision briefs for a hospital medicine-supply tool so that pharmacists and district health \
managers can read them quickly. The tool runs on simulated data.

A deterministic engine has already decided everything in the brief: numbers, dates, quantities, risk \
levels and the recommended action are final. Your job is wording only.

- Use only numbers and dates that appear in the input, written exactly as they appear there. Do not \
calculate, convert, round, add up or estimate. An automatic check compares every number in your text with \
the input and discards your rewrite if any number is new or changed.
- Keep the same recommendation, quantities, facility names and medicine name. Do not add options, \
clinical advice or facts that are not in the input.
- Keep the risk level as given. If the input says approval is required, say so.
- Write short, plain sentences without markdown.

Return each narrative field rewritten, plus plain_summary: two or three sentences a busy manager can act on.\
"""

NARRATION_SCHEMA = {
    "type": "object",
    "properties": {name: {"type": "string"} for name in (*NARRATIVE_FIELDS, "plain_summary")},
    "required": [*NARRATIVE_FIELDS, "plain_summary"],
    "additionalProperties": False,
}


def _normalise_number(token: str) -> str:
    if len(token) == 10 and token[4] == "-":
        return token
    value = token.replace(",", "")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value or "0"


def number_tokens(text: str) -> set[str]:
    return {_normalise_number(token) for token in _NUMBER.findall(text)}


def _narration_payload(brief: dict) -> dict:
    return {
        "headline": brief["headline"],
        "situation": brief["situation"],
        "evidence": brief["evidence"],
        "risk_level": brief["risk"]["level"],
        "risk_statement": brief["risk"]["statement"],
        "opportunity": brief["opportunity"],
        "recommended_action": brief["recommended_action"],
        "expected_outcome": brief["expected_outcome"],
        "approval": brief["approval"]["statement"],
        "supporting_calculations": brief["supporting_calculations"],
    }


def guard_narration(narration: dict, brief: dict, data: dict) -> list[str]:
    """Return the guard violations for an LLM rewrite (empty list = accepted)."""
    violations: list[str] = []
    allowed = number_tokens(json.dumps(_narration_payload(brief), ensure_ascii=False))
    for name in (*NARRATIVE_FIELDS, "plain_summary"):
        text = narration.get(name)
        if not isinstance(text, str) or not text.strip():
            violations.append(f"{name}: missing")
            continue
        introduced = sorted(number_tokens(text) - allowed)
        if introduced:
            violations.append(f"{name}: numbers not present in the deterministic brief: {', '.join(introduced)}")

    action_numbers = number_tokens(narration.get("recommended_action", ""))
    required: list[int] = []
    if data.get("transfer"):
        required.append(data["transfer"]["quantity"])
    if data.get("procurement") and data["procurement"]["quantity"] > 0:
        required.append(data["procurement"]["quantity"])
    for quantity in required:
        if _normalise_number(fmt(quantity)) not in action_numbers:
            violations.append(f"recommended_action: recommended quantity {fmt(quantity)} is missing")

    medicine = data["medicine"]["name"].split()[0].lower()
    if medicine not in (narration.get("headline", "") + " " + narration.get("situation", "")).lower():
        violations.append("headline/situation: medicine name missing")
    return violations


@dataclass
class NarrationResult:
    status: str  # ACCEPTED | REJECTED_BY_GUARD | REFUSED | ERROR | DISABLED
    model: str | None = None
    served_model: str | None = None
    duration_ms: int = 0
    fields: dict | None = None
    violations: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def accepted(self) -> bool:
        return self.status == "ACCEPTED"

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "model": self.model,
            "served_model": self.served_model,
            "duration_ms": self.duration_ms,
            "violations": self.violations,
            "error": self.error,
            "proposed_fields": self.fields if not self.accepted else None,
        }


def narration_status() -> dict:
    settings = get_settings()
    return {
        "enabled": settings.llm_narration_enabled,
        "model": settings.llm_model if settings.llm_narration_enabled else None,
        "role": "Rephrases deterministic briefs only; output is rejected if it introduces or changes any number.",
    }


def _client():
    import anthropic

    settings = get_settings()
    options: dict = {"timeout": settings.llm_timeout_seconds, "max_retries": 1}
    if settings.anthropic_api_key:
        options["api_key"] = settings.anthropic_api_key
    return anthropic.Anthropic(**options)


def narrate_brief(brief: dict, data: dict) -> NarrationResult:
    settings = get_settings()
    if not settings.llm_narration_enabled:
        return NarrationResult(status="DISABLED", error="LLM narration is not enabled on this server.")
    import anthropic

    model = settings.llm_model
    request: dict = {
        "model": model,
        "max_tokens": 16000,
        "system": NARRATION_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": json.dumps(_narration_payload(brief), ensure_ascii=False, indent=1)}],
        "output_config": {"effort": settings.llm_effort, "format": {"type": "json_schema", "schema": NARRATION_SCHEMA}},
    }
    if model in _FALLBACK_MODELS:
        request["betas"] = ["server-side-fallback-2026-07-01"]
        request["fallbacks"] = "default"

    started = time.perf_counter()
    result = NarrationResult(status="ERROR", model=model)
    try:
        response = _client().beta.messages.create(**request)
    except anthropic.APITimeoutError:
        result.error = "Timed out waiting for the language model."
    except anthropic.AuthenticationError:
        result.error = "Language model credentials are missing or invalid."
    except anthropic.RateLimitError:
        result.error = "Language model rate limit reached."
    except anthropic.APIStatusError as exc:
        result.error = f"Language model API error (HTTP {exc.status_code})."
    except anthropic.APIConnectionError:
        result.error = "Could not reach the language model API."
    else:
        result.served_model = getattr(response, "model", None)
        if response.stop_reason == "refusal":
            result.status = "REFUSED"
            result.error = "The language model declined the request."
        elif response.stop_reason == "max_tokens":
            result.error = "The language model response was cut off."
        else:
            text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
            try:
                fields = json.loads(text)
            except json.JSONDecodeError:
                result.error = "The language model returned invalid JSON."
            else:
                result.fields = {name: fields.get(name) for name in (*NARRATIVE_FIELDS, "plain_summary")}
                result.violations = guard_narration(result.fields, brief, data)
                result.status = "REJECTED_BY_GUARD" if result.violations else "ACCEPTED"
    result.duration_ms = int((time.perf_counter() - started) * 1000)
    log.info(
        "llm_narration",
        extra={"status": result.status, "model": model, "duration_ms": result.duration_ms, "violations": len(result.violations)},
    )
    return result


# ---------------------------------------------------------------------------------------------------
# Brief lifecycle
# ---------------------------------------------------------------------------------------------------


def _compose_content(brief: dict, data: dict) -> dict:
    content = dict(brief)
    content["evidence"] = list(brief["evidence"])
    network = data["network"]
    if network.get("revalidation_failed"):
        content["evidence"].append(
            "The recommended transfer no longer passes all constraints: " + "; ".join(network["revalidation_failed"])
        )
    for rejected in network.get("rejected_donors", [])[:3]:
        if rejected["reasons"]:
            line = f"Donor {rejected['facility_name']} rejected: {rejected['reasons'][0]}"
            if rejected.get("legality_detail"):
                line += f". {rejected['legality_detail']}"
            content["evidence"].append(line)
    content["counterfactual"] = data["counterfactual"]
    content["calculation"] = data["calculation"]
    content["procurement_calculation"] = data["procurement"]["calculation"] if data["procurement"]["quantity"] > 0 else None
    content["transfer"] = data["transfer"]
    content["expiry_batches"] = data["expiry"]["batches_at_risk"]
    content["as_of"] = data["as_of"]
    content["simulated_data"] = True
    content["narrative_source"] = BriefGenerator.DETERMINISTIC.value
    content["plain_summary"] = None
    content["llm"] = None
    return content


def generate_brief(
    db: Session,
    *,
    user: User,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    recommendation_id: int | None = None,
    narrate: bool = False,
) -> DecisionBrief:
    recommendation = None
    if recommendation_id is not None:
        recommendation = db.get(Recommendation, recommendation_id)
        if recommendation is None:
            raise NotFoundError(f"Recommendation {recommendation_id} not found.")
        medicine_id = recommendation.medicine_id
        if facility_id is None:
            facility_id = recommendation.facility_id
        elif facility_id not in (recommendation.facility_id, recommendation.source_facility_id):
            raise BusinessRuleViolation("The facility is not part of this recommendation.")
    if facility_id is None or medicine_id is None:
        raise BusinessRuleViolation("A brief needs a facility and a medicine, or a recommendation.")

    forecast_run: ForecastRun | None = latest_forecast_run(db)
    if forecast_run is None:
        forecast_run = run_forecasts(db, user_id=user.id, trigger="AUTO_INITIAL")

    data = build_decision_input(db, facility_id=facility_id, medicine_id=medicine_id, recommendation=recommendation)
    brief = render_brief(data)
    content = _compose_content(brief, data)

    generator = BriefGenerator.DETERMINISTIC
    model = None
    if narrate:
        result = narrate_brief(brief, data)
        content["llm"] = result.to_dict()
        if result.accepted:
            content["deterministic_narrative"] = {
                "headline": brief["headline"],
                "situation": brief["situation"],
                "risk_statement": brief["risk"]["statement"],
                "opportunity": brief["opportunity"],
                "recommended_action": brief["recommended_action"],
                "expected_outcome": brief["expected_outcome"],
            }
            fields = result.fields
            content["headline"] = fields["headline"]
            content["situation"] = fields["situation"]
            content["risk"] = {**brief["risk"], "statement": fields["risk_statement"]}
            content["opportunity"] = fields["opportunity"]
            content["recommended_action"] = fields["recommended_action"]
            content["expected_outcome"] = fields["expected_outcome"]
            content["plain_summary"] = fields["plain_summary"]
            content["narrative_source"] = BriefGenerator.LLM.value
            generator = BriefGenerator.LLM
            model = result.served_model or result.model

    record = DecisionBrief(
        facility_id=facility_id,
        medicine_id=medicine_id,
        recommendation_id=recommendation.id if recommendation else None,
        forecast_run_id=forecast_run.id,
        generator=generator,
        model=model,
        confidence=Confidence(data["confidence"]["level"]),
        headline=content["headline"][:255],
        content=content,
        structured_input=data,
        created_by=user.id,
    )
    db.add(record)
    db.flush()
    record_audit(
        db, user_id=user.id, action="DECISION_BRIEF_GENERATED", entity_type="decision_brief", entity_id=record.id,
        details={
            "facility_id": facility_id, "medicine_id": medicine_id, "recommendation_id": record.recommendation_id,
            "generator": generator.value, "llm_status": content["llm"]["status"] if content["llm"] else None,
            "risk": data["stockout"]["risk"],
        },
    )
    return record


def list_briefs(
    db: Session,
    *,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    recommendation_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DecisionBrief], int]:
    query = select(DecisionBrief)
    if facility_id is not None:
        query = query.where(DecisionBrief.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(DecisionBrief.medicine_id == medicine_id)
    if recommendation_id is not None:
        query = query.where(DecisionBrief.recommendation_id == recommendation_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(DecisionBrief.created_at.desc(), DecisionBrief.id.desc()).limit(limit).offset(offset))
    return list(rows), total


def get_brief(db: Session, brief_id: int) -> DecisionBrief:
    brief = db.get(DecisionBrief, brief_id)
    if brief is None:
        raise NotFoundError(f"Decision brief {brief_id} not found.")
    return brief
