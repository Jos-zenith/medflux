"""Request dependencies: database session, authenticated user, permission checks, pagination."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AuthenticationError, PermissionDenied
from app.core.permissions import effective_permissions
from app.core.security import decode_token
from app.models import User
from app.models.enums import RoleCode
from app.services.settings_service import get_engine_parameters

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token from /api/v1/auth/login")

DbSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class CurrentUser:
    user: User
    permissions: frozenset[str]

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def is_admin(self) -> bool:
        return self.user.role.code == RoleCode.ADMIN

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def load_permissions(db: Session, user: User) -> frozenset[str]:
    governance = get_engine_parameters(db).governance
    return frozenset(effective_permissions(user.role.code, list(user.role.permissions), governance))


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication required: send 'Authorization: Bearer <access token>'.")
    try:
        claims = decode_token(credentials.credentials, "access")
        user_id = int(claims["sub"])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Access token has expired; refresh it.") from exc
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid access token.") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("This account is inactive or no longer exists.")
    return CurrentUser(user=user, permissions=load_permissions(db, user))


AuthUser = Annotated[CurrentUser, Depends(get_current_user)]


def require(*permissions: str) -> Callable[..., CurrentUser]:
    """Dependency factory enforcing that the caller holds every listed permission."""

    def dependency(current: AuthUser) -> CurrentUser:
        missing = [permission for permission in permissions if not current.has(permission)]
        if missing:
            raise PermissionDenied(
                f"Your role ({current.user.role.name}) lacks the required permission: {', '.join(missing)}.",
                {"missing": missing},
            )
        return current

    return dependency


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


def pagination(
    limit: Annotated[int, Query(ge=1, le=500, description="Page size")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip")] = 0,
) -> Pagination:
    return Pagination(limit=limit, offset=offset)


Paging = Annotated[Pagination, Depends(pagination)]

IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=100,
        description="Optional client-generated key; a retried request with the same key replays the first response.",
    ),
]


def ensure_facility_scope(current: CurrentUser, facility_id: int, action: str = "act") -> None:
    """Facility-bound staff may only change stock at their own facility; network roles and admins may act anywhere."""
    if current.is_admin or current.user.facility_id is None:
        return
    if current.user.facility_id != facility_id:
        raise PermissionDenied(f"You can only {action} for your own facility.", {"facility_id": facility_id})
