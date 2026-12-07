"""Idempotency protection for sensitive operations (stock movements, approvals, completions, orders).

Clients send an ``Idempotency-Key`` header. The first successful response is stored; a retry with the same
key and payload replays it instead of repeating the operation. Reusing a key with a different payload is
rejected.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models import IdempotencyRecord


def _hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(jsonable_encoder(payload), sort_keys=True).encode()).hexdigest()


def run_idempotent(
    db: Session,
    *,
    key: str | None,
    user_id: int,
    endpoint: str,
    payload: Any,
    operation: Callable[[], Any],
    status_code: int = 200,
) -> tuple[Any, bool]:
    """Run ``operation`` (which must not commit) at most once per key. Returns (response, replayed)."""
    if not key:
        result = jsonable_encoder(operation())
        db.commit()
        return result, False

    request_hash = _hash(payload)
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.key == key, IdempotencyRecord.user_id == user_id, IdempotencyRecord.endpoint == endpoint
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ConflictError("Idempotency-Key was already used with a different request payload.")
        return existing.response_body, True

    result = jsonable_encoder(operation())
    db.add(
        IdempotencyRecord(
            key=key,
            user_id=user_id,
            endpoint=endpoint,
            request_hash=request_hash,
            status_code=status_code,
            response_body=result,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:  # a concurrent request with the same key won the race
        db.rollback()
        raise ConflictError("A request with this Idempotency-Key is already being processed.") from exc
    return result, False
