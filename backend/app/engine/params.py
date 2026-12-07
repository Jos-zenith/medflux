"""Configurable engine parameters.

Every threshold, buffer and weight used by the intelligence engine lives here (no magic numbers in the
algorithms). Values are persisted in ``system_settings`` and editable by administrators.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

ForecastMethod = Literal["EWMA", "WEIGHTED_MA", "MA_7", "MA_30"]


class RiskThresholds(BaseModel):
    """Stockout risk by days until projected stockout (inclusive upper bounds)."""

    critical_max_days: int = Field(3, ge=0)
    high_max_days: int = Field(7, ge=0)
    medium_max_days: int = Field(14, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> "RiskThresholds":
        if not self.critical_max_days < self.high_max_days < self.medium_max_days:
            raise ValueError("risk thresholds must satisfy critical < high < medium")
        return self


class ExpiryThresholds(BaseModel):
    """Expiry status by remaining shelf life in days (inclusive upper bounds)."""

    critical_max_days: int = Field(7, ge=1)
    high_max_days: int = Field(30, ge=1)
    medium_max_days: int = Field(60, ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> "ExpiryThresholds":
        if not self.critical_max_days < self.high_max_days < self.medium_max_days:
            raise ValueError("expiry thresholds must satisfy critical < high < medium")
        return self


class ForecastParams(BaseModel):
    method: ForecastMethod = "EWMA"
    lookback_days: int = Field(90, ge=14, le=365)
    ewma_span_days: int = Field(14, ge=2, le=60)
    # Weighted rolling average across 7/14/30-day windows (PRD Module A).
    weight_7: float = Field(0.5, ge=0)
    weight_14: float = Field(0.3, ge=0)
    weight_30: float = Field(0.2, ge=0)
    min_window_coverage: float = Field(0.7, gt=0, le=1, description="Share of days in a window that must be observed")
    min_history_days_for_model: int = Field(14, ge=7)
    outlier_robust_z: float = Field(3.5, gt=0)
    trend_adjustment: bool = False
    trend_lookahead_days: int = Field(7, ge=1, le=30)
    projection_horizon_days: int = Field(120, ge=30, le=365)
    backtest_holdout_days: int = Field(14, ge=7, le=30)
    assumed_shelf_life_days_for_inbound: int = Field(540, ge=30)


class TransferParams(BaseModel):
    # Logistics model
    road_distance_factor: float = Field(1.3, ge=1.0, description="Road km per straight-line km")
    average_speed_kmh: float = Field(45.0, gt=0)
    driving_hours_per_day: float = Field(8.0, gt=0)
    dispatch_days: int = Field(1, ge=0, description="Picking, packing and paperwork before departure")
    max_transit_days: int = Field(3, ge=1)
    cost_base: float = Field(40.0, ge=0)
    cost_per_km: float = Field(0.9, ge=0)
    cold_chain_surcharge: float = Field(35.0, ge=0)
    cold_chain_max_drive_hours: float = Field(8.0, gt=0, description="Validated cold-box duration")
    max_units_per_transfer: int = Field(5000, ge=1)
    # Expiry safety
    handling_buffer_days: int = Field(3, ge=0, description="Stock must be consumed this many days before expiry")
    min_usable_days_at_recipient: int = Field(14, ge=1, description="Minimum shelf life left after arrival and buffer")
    # Demand coverage
    recipient_target_cover_days: int = Field(14, ge=1)
    donor_min_protection_days: int = Field(21, ge=1, description="Donor must keep safety stock for at least this long")
    min_transfer_units: int = Field(5, ge=1)
    max_donors_per_recipient: int = Field(2, ge=1, le=5)
    trigger_risk_levels: list[Literal["CRITICAL", "HIGH", "MEDIUM"]] = ["CRITICAL", "HIGH"]
    min_wastage_units_for_rebalance: int = Field(10, ge=1)
    # Multi-objective weights: J = w_u*U + w_w*W + w_c*C + w_r*R, all expressed in currency.
    weight_unmet_demand: float = Field(3.0, ge=0, description="Multiplier on unit cost per unit of unmet demand")
    weight_wastage: float = Field(1.0, ge=0, description="Multiplier on unit cost per unit wasted")
    weight_transport_cost: float = Field(1.0, ge=0)
    weight_donor_risk: float = Field(2.0, ge=0, description="Multiplier on unit cost per unit of donor buffer eroded")
    donor_buffer_days: int = Field(7, ge=0, description="Donor comfort buffer above safety stock, in days of demand")


class GovernanceParams(BaseModel):
    inventory_manager_can_approve: bool = True
    require_separate_approver: bool = False


class EngineParameters(BaseModel):
    risk: RiskThresholds = RiskThresholds()
    expiry: ExpiryThresholds = ExpiryThresholds()
    forecast: ForecastParams = ForecastParams()
    transfer: TransferParams = TransferParams()
    governance: GovernanceParams = GovernanceParams()

    @property
    def model_version(self) -> str:
        return f"medflux-forecast-1.0/{self.forecast.method}"
