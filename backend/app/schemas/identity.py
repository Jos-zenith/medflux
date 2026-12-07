"""Authentication, users, roles and audit schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.models.enums import RoleCode
from app.schemas.common import Schema

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class LoginRequest(Schema):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class RefreshRequest(Schema):
    refresh_token: str = Field(min_length=10)


class UserOut(Schema):
    id: int
    name: str
    email: str
    role_code: RoleCode
    role_name: str
    facility_id: int | None
    facility_name: str | None
    is_active: bool
    last_login_at: datetime | None
    permissions: list[str] = []


class TokenResponse(Schema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access-token lifetime in seconds")
    user: UserOut


class UserCreate(Schema):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(min_length=10, max_length=256)
    role_code: RoleCode
    facility_id: int | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class UserUpdate(Schema):
    name: str | None = Field(None, min_length=2, max_length=120)
    role_code: RoleCode | None = None
    facility_id: int | None = None
    clear_facility: bool = False
    is_active: bool | None = None
    password: str | None = Field(None, min_length=10, max_length=256)


class RoleOut(Schema):
    id: int
    code: RoleCode
    name: str
    description: str
    permissions: list[str]


class AuditLogOut(Schema):
    id: int
    user_id: int | None
    user_name: str | None
    action: str
    entity_type: str
    entity_id: str | None
    details: dict[str, Any]
    created_at: datetime
