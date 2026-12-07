"""Shared recommendation queries and lifecycle (dismissal). Recommendations never move stock."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models import Recommendation, RecommendationRun
from app.models.enums import PRIORITY_ORDER, EngineName, Priority, RecommendationStatus, RecommendationType
from app.services.audit import record_audit


def list_recommendations(
    db: Session,
    *,
    rec_type: RecommendationType | None = None,
    status: RecommendationStatus | None = RecommendationStatus.OPEN,
    priority: Priority | None = None,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    mode: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Recommendation], int]:
    query = select(Recommendation)
    if rec_type is not None:
        query = query.where(Recommendation.type == rec_type)
    if status is not None:
        query = query.where(Recommendation.status == status)
    if priority is not None:
        query = query.where(Recommendation.priority == priority)
    if facility_id is not None:
        query = query.where((Recommendation.facility_id == facility_id) | (Recommendation.source_facility_id == facility_id))
    if medicine_id is not None:
        query = query.where(Recommendation.medicine_id == medicine_id)
    rows = list(db.scalars(query))
    if mode is not None:
        rows = [r for r in rows if (r.evidence or {}).get("mode") == mode]
    rows.sort(key=lambda r: (PRIORITY_ORDER[r.priority], -(r.score or 0.0), -r.id))
    return rows[offset : offset + limit], len(rows)


def get_recommendation(db: Session, recommendation_id: int) -> Recommendation:
    rec = db.get(Recommendation, recommendation_id)
    if rec is None:
        raise NotFoundError(f"Recommendation {recommendation_id} not found.")
    return rec


def latest_run(db: Session, engine: EngineName) -> RecommendationRun | None:
    return db.scalar(select(RecommendationRun).where(RecommendationRun.engine == engine).order_by(RecommendationRun.id.desc()).limit(1))


def dismiss_recommendation(db: Session, *, recommendation_id: int, user_id: int, reason: str) -> Recommendation:
    rec = db.scalar(select(Recommendation).where(Recommendation.id == recommendation_id).with_for_update(of=Recommendation))
    if rec is None:
        raise NotFoundError(f"Recommendation {recommendation_id} not found.")
    if rec.status != RecommendationStatus.OPEN:
        raise ConflictError(f"Recommendation is already {rec.status.value.lower()}.")
    rec.status = RecommendationStatus.DISMISSED
    rec.resolved_at = datetime.now(UTC)
    rec.resolved_by = user_id
    evidence = dict(rec.evidence or {})
    evidence["dismissal"] = {"reason": reason, "by": user_id, "at": rec.resolved_at.isoformat()}
    rec.evidence = evidence
    db.flush()
    record_audit(
        db, user_id=user_id, action="RECOMMENDATION_DISMISSED", entity_type="recommendation", entity_id=rec.id,
        details={"type": rec.type.value, "reason": reason, "quantity": rec.quantity},
    )
    return rec


def open_counts(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Recommendation.type, func.count()).where(Recommendation.status == RecommendationStatus.OPEN).group_by(Recommendation.type)
    ).all()
    return {t.value: c for t, c in rows}
