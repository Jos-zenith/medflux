"""Forecast runs and snapshots, engine runs, recommendations and decision briefs.

Provenance chain: recommendation -> recommendation_run -> forecast_run -> forecast_snapshots.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.enums import (
    BriefGenerator,
    Confidence,
    EngineName,
    Priority,
    RecommendationStatus,
    RecommendationType,
    RiskLevel,
)
from app.models.network import Facility, Medicine


class ForecastRun(CreatedAtMixin, Base):
    __tablename__ = "forecast_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    model_version: Mapped[str] = mapped_column(String(40), nullable=False)
    method: Mapped[str] = mapped_column(String(40), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    series_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    trigger: Mapped[str] = mapped_column(String(60), nullable=False)
    triggered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ForecastSnapshot(Base):
    __tablename__ = "forecast_snapshots"
    __table_args__ = (Index("ix_forecast_snapshots_series", "facility_id", "medicine_id", "as_of_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[str] = mapped_column(String(40), nullable=False)
    forecast_daily_demand: Mapped[float] = mapped_column(Float, nullable=False)
    physical_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    usable_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    safety_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    days_of_cover: Mapped[float | None] = mapped_column(Float)
    projected_stockout_date: Mapped[date | None] = mapped_column(Date)
    days_until_stockout: Mapped[int | None] = mapped_column(Integer)
    risk_level: Mapped[RiskLevel] = mapped_column(enum_column(RiskLevel, "risk_level"), nullable=False, index=True)
    confidence: Mapped[Confidence] = mapped_column(enum_column(Confidence, "confidence"), nullable=False)
    data_quality: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    calculation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    facility: Mapped[Facility] = relationship(lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")


class RecommendationRun(CreatedAtMixin, Base):
    __tablename__ = "recommendation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    engine: Mapped[EngineName] = mapped_column(enum_column(EngineName, "engine_name"), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    forecast_run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id"), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    triggered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class Recommendation(CreatedAtMixin, Base):
    __tablename__ = "recommendations"
    __table_args__ = (Index("ix_recommendations_series", "type", "facility_id", "medicine_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recommendation_runs.id"), nullable=False, index=True)
    type: Mapped[RecommendationType] = mapped_column(
        enum_column(RecommendationType, "recommendation_type"), nullable=False
    )
    priority: Mapped[Priority] = mapped_column(enum_column(Priority, "priority"), nullable=False)
    status: Mapped[RecommendationStatus] = mapped_column(
        enum_column(RecommendationStatus, "recommendation_status"), nullable=False, index=True
    )
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    source_facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    facility: Mapped[Facility] = relationship(foreign_keys=[facility_id], lazy="joined")
    source_facility: Mapped[Facility | None] = relationship(foreign_keys=[source_facility_id], lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")
    run: Mapped[RecommendationRun] = relationship(lazy="joined")


class DecisionBrief(CreatedAtMixin, Base):
    __tablename__ = "decision_briefs"

    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    recommendation_id: Mapped[int | None] = mapped_column(ForeignKey("recommendations.id"))
    forecast_run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id"), nullable=False)
    generator: Mapped[BriefGenerator] = mapped_column(enum_column(BriefGenerator, "brief_generator"), nullable=False)
    model: Mapped[str | None] = mapped_column(String(80))
    confidence: Mapped[Confidence] = mapped_column(enum_column(Confidence, "brief_confidence"), nullable=False)
    headline: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    structured_input: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    facility: Mapped[Facility] = relationship(lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")
