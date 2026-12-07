"""Risk classification and data-derived confidence."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engine.forecasting import DemandForecast
from app.engine.params import ExpiryThresholds, RiskThresholds
from app.models.enums import Confidence, ExpiryRisk, RiskLevel


def classify_stockout_risk(days_until_stockout: int | None, thresholds: RiskThresholds) -> RiskLevel:
    """Classify by the day index of the first projected shortfall (None = none within horizon)."""
    if days_until_stockout is None:
        return RiskLevel.LOW
    if days_until_stockout <= thresholds.critical_max_days:
        return RiskLevel.CRITICAL
    if days_until_stockout <= thresholds.high_max_days:
        return RiskLevel.HIGH
    if days_until_stockout <= thresholds.medium_max_days:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def classify_expiry(days_to_expiry: int, thresholds: ExpiryThresholds) -> ExpiryRisk:
    if days_to_expiry <= 0:
        return ExpiryRisk.EXPIRED
    if days_to_expiry <= thresholds.critical_max_days:
        return ExpiryRisk.CRITICAL
    if days_to_expiry <= thresholds.high_max_days:
        return ExpiryRisk.HIGH
    if days_to_expiry <= thresholds.medium_max_days:
        return ExpiryRisk.MEDIUM
    return ExpiryRisk.NORMAL


@dataclass
class ConfidenceAssessment:
    level: Confidence
    score: float
    factors: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"level": self.level.value, "score": round(self.score, 3), "factors": self.factors}


# Penalties are deliberately simple and published with every assessment so reviewers can audit them.
HIGH_CONFIDENCE_MIN = 0.75
MEDIUM_CONFIDENCE_MIN = 0.5


def assess_confidence(
    forecast: DemandForecast,
    *,
    method_wape: float | None = None,
    overdue_inbound: bool = False,
) -> ConfidenceAssessment:
    """Confidence derived from data quality and measured model reliability — never invented."""
    score = 1.0
    factors: list[dict] = []

    def penalise(amount: float, factor: str, detail: str) -> None:
        nonlocal score
        score -= amount
        factors.append({"factor": factor, "impact": -round(amount, 3), "detail": detail})

    if forecast.observed_days == 0:
        penalise(0.6, "history", "No consumption history.")
    elif forecast.observed_days < 14:
        penalise(0.35, "history", f"Only {forecast.observed_days} observed days.")
    elif forecast.observed_days < 30:
        penalise(0.15, "history", f"{forecast.observed_days} observed days (< 30).")

    completeness = 1 - forecast.missing_days_30 / 30
    if completeness < 0.9:
        penalise(min(0.4, (0.9 - completeness) * 1.5), "completeness", f"{completeness:.0%} of last 30 days recorded.")

    if forecast.volatility_cv is not None:
        if forecast.volatility_cv > 1.0:
            penalise(0.25, "volatility", f"Coefficient of variation {forecast.volatility_cv:.2f}.")
        elif forecast.volatility_cv > 0.6:
            penalise(0.12, "volatility", f"Coefficient of variation {forecast.volatility_cv:.2f}.")

    if any(flag.code == "STALE_DATA" for flag in forecast.flags):
        penalise(0.2, "staleness", "No recent consumption records.")
    if forecast.spikes:
        penalise(0.1, "regime_change", "Recent demand spike may indicate a change in demand.")

    if method_wape is not None:
        if method_wape > 0.5:
            penalise(0.2, "model_reliability", f"Backtest WAPE {method_wape:.0%} for this series.")
        elif method_wape > 0.35:
            penalise(0.1, "model_reliability", f"Backtest WAPE {method_wape:.0%} for this series.")
        else:
            factors.append({"factor": "model_reliability", "impact": 0, "detail": f"Backtest WAPE {method_wape:.0%}."})

    if overdue_inbound:
        penalise(0.1, "supply_uncertainty", "An inbound purchase order is overdue; arrival date is uncertain.")

    score = max(0.0, min(1.0, score))
    if score >= HIGH_CONFIDENCE_MIN:
        level = Confidence.HIGH
    elif score >= MEDIUM_CONFIDENCE_MIN:
        level = Confidence.MEDIUM
    else:
        level = Confidence.LOW
    return ConfidenceAssessment(level=level, score=score, factors=factors)
