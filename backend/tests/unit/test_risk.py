import pytest

from app.engine.params import ExpiryThresholds, RiskThresholds
from app.engine.risk import classify_expiry, classify_stockout_risk
from app.models.enums import ExpiryRisk, RiskLevel


@pytest.mark.parametrize(
    ("days", "expected"),
    [(0, "CRITICAL"), (3, "CRITICAL"), (4, "HIGH"), (7, "HIGH"), (8, "MEDIUM"), (14, "MEDIUM"), (15, "LOW"), (None, "LOW")],
)
def test_stockout_risk_thresholds(days, expected):
    assert classify_stockout_risk(days, RiskThresholds()) == RiskLevel(expected)


def test_prd_example_four_days_is_high_under_prd_thresholds():
    # PRD table: critical within 3 days, high within 4–7 days. (The PRD's illustrative card labels a
    # 4-day case "Critical"; the configured thresholds are authoritative.)
    assert classify_stockout_risk(4, RiskThresholds()) == RiskLevel.HIGH


def test_thresholds_are_configurable():
    custom = RiskThresholds(critical_max_days=5, high_max_days=10, medium_max_days=20)
    assert classify_stockout_risk(4, custom) == RiskLevel.CRITICAL
    with pytest.raises(ValueError):
        RiskThresholds(critical_max_days=8, high_max_days=7, medium_max_days=14)


@pytest.mark.parametrize(
    ("days", "expected"),
    [(-3, "EXPIRED"), (0, "EXPIRED"), (1, "CRITICAL"), (7, "CRITICAL"), (8, "HIGH"), (30, "HIGH"), (31, "MEDIUM"), (60, "MEDIUM"), (61, "NORMAL")],
)
def test_expiry_classification(days, expected):
    assert classify_expiry(days, ExpiryThresholds()) == ExpiryRisk(expected)
