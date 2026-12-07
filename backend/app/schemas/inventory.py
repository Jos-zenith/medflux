"""Batches, ledger movements, reservations and consumption."""

from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator

from app.models.enums import ConsumptionSource, ExpiryRisk, MovementType, ReservationKind, ReservationStatus
from app.schemas.common import Schema


class BatchOut(Schema):
    id: int
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    unit: str
    batch_no: str
    manufacturing_date: date
    expiry_date: date
    days_to_expiry: int
    expiry_status: ExpiryRisk
    quantity: int
    reserved: int
    usable: int
    unit_cost: float
    received_date: date
    storage_location: str
    source_batch_id: int | None
    version: int


class MovementOut(Schema):
    id: int
    batch_id: int
    batch_no: str
    facility_id: int
    facility_name: str
    medicine_id: int
    medicine_name: str
    movement_type: MovementType
    quantity: int
    balance_after: int
    business_date: date
    reference_type: str | None
    reference_id: str | None
    reason: str
    performed_by: int | None
    performed_by_name: str | None
    occurred_at: datetime


class MovementCreate(Schema):
    batch_id: int
    movement_type: Literal["ADJUSTMENT", "EXPIRY_WRITE_OFF"]
    quantity: int = Field(description="Signed change: negative reduces stock")
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _non_zero(self) -> "MovementCreate":
        if self.quantity == 0:
            raise ValueError("quantity must not be zero")
        return self


class ReceiptCreate(Schema):
    facility_id: int
    medicine_id: int
    batch_no: str = Field(min_length=2, max_length=60)
    manufacturing_date: date
    expiry_date: date
    quantity: int = Field(gt=0, le=1_000_000)
    unit_cost: float | None = Field(None, gt=0)
    storage_location: str = Field("", max_length=80)
    reason: str = Field("Goods received", min_length=3, max_length=500)


class ReservationCreate(Schema):
    batch_id: int
    quantity: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)


class ReservationOut(Schema):
    id: int
    batch_id: int
    batch_no: str
    facility_id: int
    medicine_id: int
    quantity: int
    kind: ReservationKind
    status: ReservationStatus
    reference_type: str | None
    reference_id: str | None
    reason: str
    created_by: int | None
    created_at: datetime
    resolved_at: datetime | None


class ConsumptionCreate(Schema):
    facility_id: int
    medicine_id: int
    quantity: int = Field(gt=0, le=1_000_000)
    date: dt.date | None = Field(None, description="Business date; defaults to the simulation date")


class ConsumptionBulkCreate(Schema):
    entries: list[ConsumptionCreate] = Field(min_length=1, max_length=500)


class ConsumptionOut(Schema):
    id: int
    facility_id: int
    medicine_id: int
    date: dt.date
    quantity: int
    source: ConsumptionSource
