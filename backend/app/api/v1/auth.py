"""Authentication, users, roles and the audit trail."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import AuthUser, CurrentUser, DbSession, Paging, load_permissions, require
from app.api.serializers import audit_out, user_out
from app.core.config import get_settings
from app.core.errors import AuthenticationError, ConflictError, NotFoundError
from app.core.permissions import AUDIT_READ, USERS_MANAGE
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.models import AuditLog, Facility, Role, User
from app.schemas.common import Page
from app.schemas.identity import (
    AuditLogOut,
    LoginRequest,
    RefreshRequest,
    RoleOut,
    TokenResponse,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.services.audit import record_audit

router = APIRouter(tags=["auth & users"])

# Verifying against a dummy hash for unknown emails keeps response time independent of account existence.
_DUMMY_HASH = hash_password("medflux-timing-equaliser", iterations=get_settings().password_hash_iterations)


def _tokens(db, user: User) -> TokenResponse:
    settings = get_settings()
    return TokenResponse(
        access_token=create_token(user.id, "access", {"role": user.role.code.value}),
        refresh_token=create_token(user.id, "refresh"),
        expires_in=settings.access_token_minutes * 60,
        user=user_out(user, load_permissions(db, user)),
    )


@router.post("/auth/login", response_model=TokenResponse, summary="Exchange email and password for JWT tokens")
def login(body: LoginRequest, db: DbSession) -> TokenResponse:
    user = db.scalar(select(User).where(func.lower(User.email) == body.email))
    valid = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid or not user.is_active:
        record_audit(
            db, user_id=user.id if user else None, action="LOGIN_FAILED", entity_type="user",
            entity_id=user.id if user else None, details={"reason": "inactive" if user and valid else "bad_credentials"},
        )
        db.commit()
        raise AuthenticationError("Incorrect email or password.")
    user.last_login_at = datetime.now(UTC)
    record_audit(db, user_id=user.id, action="LOGIN", entity_type="user", entity_id=user.id)
    db.commit()
    return _tokens(db, user)


@router.post("/auth/refresh", response_model=TokenResponse, summary="Rotate tokens using a refresh token")
def refresh(body: RefreshRequest, db: DbSession) -> TokenResponse:
    try:
        claims = decode_token(body.refresh_token, "refresh")
        user = db.get(User, int(claims["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid or expired refresh token.") from exc
    if user is None or not user.is_active:
        raise AuthenticationError("This account is inactive or no longer exists.")
    return _tokens(db, user)


@router.get("/auth/me", response_model=UserOut, summary="Current user and effective permissions")
def me(current: AuthUser) -> UserOut:
    return user_out(current.user, current.permissions)


@router.get("/roles", response_model=list[RoleOut])
def list_roles(db: DbSession, _: AuthUser) -> list[RoleOut]:
    return [RoleOut.model_validate(role) for role in db.scalars(select(Role).order_by(Role.id))]


@router.get("/users", response_model=Page[UserOut])
def list_users(
    db: DbSession, paging: Paging, _: Annotated[CurrentUser, Depends(require(USERS_MANAGE))]
) -> Page[UserOut]:
    total = db.scalar(select(func.count()).select_from(User)) or 0
    users = db.scalars(select(User).order_by(User.id).limit(paging.limit).offset(paging.offset))
    return Page(items=[user_out(u, load_permissions(db, u)) for u in users], total=total, limit=paging.limit, offset=paging.offset)


def _role(db, code) -> Role:
    role = db.scalar(select(Role).where(Role.code == code))
    if role is None:
        raise NotFoundError(f"Role {code} not found.")
    return role


def _check_facility(db, facility_id: int | None) -> None:
    if facility_id is not None and db.get(Facility, facility_id) is None:
        raise NotFoundError(f"Facility {facility_id} not found.")


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate, db: DbSession, current: Annotated[CurrentUser, Depends(require(USERS_MANAGE))]
) -> UserOut:
    if db.scalar(select(User).where(func.lower(User.email) == body.email)):
        raise ConflictError("A user with this email already exists.")
    _check_facility(db, body.facility_id)
    user = User(
        name=body.name.strip(), email=body.email, password_hash=hash_password(body.password),
        role_id=_role(db, body.role_code).id, facility_id=body.facility_id, is_active=True,
    )
    db.add(user)
    db.flush()
    record_audit(db, user_id=current.id, action="USER_CREATED", entity_type="user", entity_id=user.id,
                 details={"email": user.email, "role": body.role_code.value, "facility_id": body.facility_id})
    db.commit()
    db.refresh(user)
    return user_out(user, load_permissions(db, user))


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate, db: DbSession, current: Annotated[CurrentUser, Depends(require(USERS_MANAGE))]
) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} not found.")
    changes: dict = {}
    if body.name is not None:
        user.name = body.name.strip()
        changes["name"] = user.name
    if body.role_code is not None:
        if user.id == current.id and body.role_code != user.role.code:
            raise ConflictError("You cannot change your own role.")
        user.role_id = _role(db, body.role_code).id
        changes["role"] = body.role_code.value
    if body.clear_facility:
        user.facility_id = None
        changes["facility_id"] = None
    elif body.facility_id is not None:
        _check_facility(db, body.facility_id)
        user.facility_id = body.facility_id
        changes["facility_id"] = body.facility_id
    if body.is_active is not None:
        if user.id == current.id and not body.is_active:
            raise ConflictError("You cannot deactivate your own account.")
        user.is_active = body.is_active
        changes["is_active"] = body.is_active
    if body.password is not None:
        user.password_hash = hash_password(body.password)
        changes["password"] = "changed"
    record_audit(db, user_id=current.id, action="USER_UPDATED", entity_type="user", entity_id=user.id, details=changes)
    db.commit()
    db.expire(user)
    return user_out(user, load_permissions(db, user))


@router.get("/audit-logs", response_model=Page[AuditLogOut], summary="Audit trail (newest first)")
def audit_logs(
    db: DbSession,
    paging: Paging,
    _: Annotated[CurrentUser, Depends(require(AUDIT_READ))],
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    user_id: int | None = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
) -> Page[AuditLogOut]:
    query = select(AuditLog)
    if action:
        query = query.where(AuditLog.action == action)
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    if user_id is not None:
        query = query.where(AuditLog.user_id == user_id)
    if q:
        query = query.where(AuditLog.action.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(AuditLog.id.in_(select(query.subquery().c.id)))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(paging.limit)
        .offset(paging.offset)
    ).all()
    return Page(items=[audit_out(log, name) for log, name in rows], total=total, limit=paging.limit, offset=paging.offset)
