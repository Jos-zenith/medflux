"""Facilities, medicines, suppliers and stock policies."""

from __future__ import annotations

from pydantic import Field

from app.models.enums import EntityType, FacilityType, Jurisdiction, StorageRequirement
from app.schemas.common import Schema


class FacilityOut(Schema):
    id: int
    code: str
    name: str
    type: FacilityType
    region: str
    address: str
    latitude: float
    longitude: float
    has_cold_chain: bool
    is_active: bool
    legal_entity_id: int | None = None
    legal_entity_name: str | None = None
    drug_licence_no: str | None = None
    district: str | None = None


class LegalEntityOut(Schema):
    id: int
    name: str
    entity_type: EntityType
    jurisdiction: Jurisdiction
    gstin: str | None
    tax_id: str | None


class LegalEntityWithFacilitiesOut(LegalEntityOut):
    facilities: list[dict]


class FacilityEntityOut(Schema):
    facility_id: int
    facility_name: str
    drug_licence_no: str | None
    district: str | None
    entity: LegalEntityOut | None
    # Plain-language consequence for transfers (what the legality check will do for this facility).
    transfer_rule: str


class FacilityCreate(Schema):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z0-9-]+$")
    name: str = Field(min_length=3, max_length=160)
    type: FacilityType
    region: str = Field(min_length=2, max_length=80)
    address: str = Field("", max_length=255)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    has_cold_chain: bool = True
    legal_entity_id: int | None = None
    drug_licence_no: str | None = Field(None, max_length=40)
    district: str | None = Field(None, max_length=80)


class FacilityUpdate(Schema):
    name: str | None = Field(None, min_length=3, max_length=160)
    type: FacilityType | None = None
    region: str | None = Field(None, min_length=2, max_length=80)
    address: str | None = Field(None, max_length=255)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    has_cold_chain: bool | None = None
    is_active: bool | None = None
    legal_entity_id: int | None = None
    drug_licence_no: str | None = Field(None, max_length=40)
    district: str | None = Field(None, max_length=80)


class MedicineOut(Schema):
    id: int
    code: str
    generic_name: str
    strength: str
    dosage_form: str
    display_name: str
    unit: str
    storage_requirement: StorageRequirement
    therapeutic_class: str
    is_essential: bool
    unit_cost: float


class MedicineCreate(Schema):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z0-9-]+$")
    generic_name: str = Field(min_length=2, max_length=120)
    strength: str = Field(min_length=1, max_length=60)
    dosage_form: str = Field(min_length=2, max_length=60)
    unit: str = Field(min_length=1, max_length=30)
    storage_requirement: StorageRequirement = StorageRequirement.ROOM_TEMPERATURE
    therapeutic_class: str = Field(min_length=2, max_length=80)
    is_essential: bool = True
    unit_cost: float = Field(gt=0, le=100000)


class MedicineUpdate(Schema):
    unit: str | None = Field(None, min_length=1, max_length=30)
    storage_requirement: StorageRequirement | None = None
    therapeutic_class: str | None = Field(None, min_length=2, max_length=80)
    is_essential: bool | None = None
    unit_cost: float | None = Field(None, gt=0, le=100000)


class SupplierOut(Schema):
    id: int
    code: str
    name: str
    lead_time_days: int
    lead_time_variability_days: int
    on_time_rate: float


class StockPolicyOut(Schema):
    id: int
    facility_id: int
    medicine_id: int
    safety_stock: int
    review_period_days: int
    supplier_id: int
    supplier_name: str
    lead_time_days: int


class StockPolicyUpdate(Schema):
    safety_stock: int | None = Field(None, ge=0, le=1_000_000)
    review_period_days: int | None = Field(None, ge=1, le=90)
    supplier_id: int | None = None
