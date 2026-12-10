"""Recommendations, transfer proposals, purchase orders, decision briefs, scenarios and settings."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import Field, model_validator

from app.engine.params import EngineParameters
from app.engine.simulation import SimulationOverrides
from app.models.enums import (
    BriefGenerator,
    Confidence,
    LegalityMode,
    Priority,
    PurchaseOrderStatus,
    RecommendationStatus,
    RecommendationType,
    TransferMode,
    TransferStatus,
)
from app.schemas.common import MedicineRef, Ref, Schema

# --- Engine runs & recommendations ----------------------------------------------------------------


class ForecastRunOut(Schema):
    id: int
    as_of_date: date
    model_version: str
    method: str
    series_count: int
    duration_ms: int
    trigger: str
    triggered_by: int | None
    created_at: datetime
    summary: dict[str, Any]


class RecommendationRunOut(Schema):
    id: int
    engine: str
    as_of_date: date
    forecast_run_id: int
    duration_ms: int
    created_at: datetime
    summary: dict[str, Any]


class RecommendationOut(Schema):
    id: int
    run_id: int
    type: RecommendationType
    priority: Priority
    status: RecommendationStatus
    facility: Ref
    source_facility: Ref | None
    medicine: MedicineRef
    quantity: int
    score: float | None
    title: str
    explanation: str
    mode: TransferMode | None = None
    created_at: datetime
    resolved_at: datetime | None
    resolved_by: int | None
    evidence: dict[str, Any] | None = Field(None, description="Full engine evidence (detail endpoint only)")


# --- Transfers -------------------------------------------------------------------------------------


class ProposalCreate(Schema):
    recommendation_id: int | None = None
    source_facility_id: int | None = None
    destination_facility_id: int | None = None
    medicine_id: int | None = None
    quantity: int | None = Field(None, gt=0)
    notes: str = Field("", max_length=1000)
    # Manual proposals only. WASTAGE_PREVENTION evaluates need as the donor's projected expiry wastage
    # (e.g. a proposal raised from the expiry view); batch_id restricts the donor allocation to that batch.
    mode: TransferMode | None = None
    batch_id: int | None = None

    @model_validator(mode="after")
    def _source(self) -> "ProposalCreate":
        manual = (self.source_facility_id, self.destination_facility_id, self.medicine_id)
        if self.recommendation_id is None and any(value is None for value in manual):
            raise ValueError("Provide recommendation_id, or source_facility_id, destination_facility_id and medicine_id")
        if self.recommendation_id is not None and (self.mode is not None or self.batch_id is not None):
            raise ValueError("mode and batch_id apply to manual proposals; a recommendation already fixes them")
        return self


class TransferItemOut(Schema):
    id: int
    batch_id: int
    batch_no: str
    expiry_date: date
    quantity: int
    destination_batch_id: int | None


class ProposalOut(Schema):
    id: int
    proposal_no: str
    recommendation_id: int | None
    source_facility: Ref
    destination_facility: Ref
    medicine: MedicineRef
    mode: TransferMode
    status: TransferStatus
    quantity: int
    legality_mode: LegalityMode | None = None
    transit_days: int
    transport_cost: float
    expected_arrival_date: date | None
    notes: str
    created_by: int | None
    created_at: datetime
    approved_by: int | None
    approved_at: datetime | None
    rejected_by: int | None
    rejected_at: datetime | None
    rejection_reason: str | None
    completed_by: int | None
    completed_at: datetime | None
    cancelled_by: int | None
    cancelled_at: datetime | None
    version: int
    items: list[TransferItemOut]
    evidence: dict[str, Any] | None = None
    approval_validation: dict[str, Any] | None = None
    outcome: dict[str, Any] | None = None
    actors: dict[str, str] = Field(default_factory=dict)


# --- Procurement -----------------------------------------------------------------------------------


class OrderItemIn(Schema):
    medicine_id: int
    quantity: int = Field(gt=0, le=10_000_000)


class OrderCreate(Schema):
    recommendation_id: int | None = None
    facility_id: int | None = None
    supplier_id: int | None = None
    items: list[OrderItemIn] = Field(default_factory=list, max_length=100)
    notes: str = Field("", max_length=1000)
    submit: bool = True

    @model_validator(mode="after")
    def _source(self) -> "OrderCreate":
        if self.recommendation_id is None and (self.facility_id is None or not self.items):
            raise ValueError("Provide recommendation_id, or facility_id with at least one item")
        return self


class ReceiptLine(Schema):
    item_id: int
    quantity: int | None = Field(None, gt=0)
    batch_no: str | None = Field(None, min_length=2, max_length=60)
    manufacturing_date: date | None = None
    expiry_date: date | None = None


class OrderUpdate(Schema):
    status: PurchaseOrderStatus
    expected_date: date | None = None
    receipts: list[ReceiptLine] | None = None


class OrderItemOut(Schema):
    id: int
    medicine_id: int
    medicine_name: str
    unit: str
    quantity: int
    received_quantity: int
    unit_cost: float


class OrderOut(Schema):
    id: int
    po_number: str
    facility: Ref
    supplier: Ref
    status: PurchaseOrderStatus
    order_date: date
    expected_date: date
    received_date: date | None
    overdue: bool
    recommendation_id: int | None
    notes: str
    created_by: int | None
    created_at: datetime
    version: int
    total_value: float
    items: list[OrderItemOut]


# --- Decision briefs -------------------------------------------------------------------------------


class BriefRequest(Schema):
    facility_id: int | None = None
    medicine_id: int | None = None
    recommendation_id: int | None = None
    narrate: bool = Field(False, description="Ask the optional LLM to rephrase (numbers are guarded)")

    @model_validator(mode="after")
    def _target(self) -> "BriefRequest":
        if self.recommendation_id is None and (self.facility_id is None or self.medicine_id is None):
            raise ValueError("Provide recommendation_id, or facility_id and medicine_id")
        return self


class BriefOut(Schema):
    id: int
    facility: Ref
    medicine: MedicineRef
    recommendation_id: int | None
    forecast_run_id: int
    generator: BriefGenerator
    model: str | None
    confidence: Confidence
    headline: str
    created_by: int | None
    created_at: datetime
    content: dict[str, Any] | None = None
    structured_input: dict[str, Any] | None = None


# --- Simulation ------------------------------------------------------------------------------------


class EvaluateRequest(Schema):
    facility_id: int
    medicine_id: int
    donor_facility_id: int | None = None
    overrides: SimulationOverrides = Field(default_factory=SimulationOverrides)


class ScenarioCreate(Schema):
    name: str = Field(min_length=3, max_length=120)
    description: str = Field("", max_length=500)
    facility_id: int
    medicine_id: int
    donor_facility_id: int | None = None
    overrides: SimulationOverrides = Field(default_factory=SimulationOverrides)


class ScenarioUpdate(Schema):
    name: str | None = Field(None, min_length=3, max_length=120)
    description: str | None = Field(None, max_length=500)
    donor_facility_id: int | None = None
    clear_donor: bool = False
    overrides: SimulationOverrides | None = None


class ScenarioOut(Schema):
    id: int
    name: str
    description: str
    facility: Ref
    medicine: MedicineRef
    donor_facility: Ref | None
    parameters: dict[str, Any]
    is_preset: bool
    created_by: int | None
    created_at: datetime
    last_run_at: datetime | None
    best_scenario: str | None = None
    last_result: dict[str, Any] | None = None


# --- Settings --------------------------------------------------------------------------------------


class SettingsOut(Schema):
    engine_parameters: EngineParameters
    simulation_date: date
    seed: int
    environment: str
    llm_narration: dict[str, Any]
    simulated_data: bool = True


class EngineParametersUpdate(Schema):
    engine_parameters: EngineParameters
