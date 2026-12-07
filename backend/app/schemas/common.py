"""Shared API schema building blocks."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(Schema, Generic[T]):
    """Paginated collection envelope used by every list endpoint."""

    items: list[T]
    total: int = Field(description="Total rows matching the filters")
    limit: int
    offset: int


class Ref(Schema):
    id: int
    name: str


class MedicineRef(Schema):
    id: int
    name: str
    unit: str


class ErrorBody(Schema):
    code: str
    message: str
    details: dict | list | None = None


class ErrorResponse(Schema):
    error: ErrorBody


class Message(Schema):
    message: str


class ReasonRequest(Schema):
    reason: str = Field(min_length=3, max_length=500)
