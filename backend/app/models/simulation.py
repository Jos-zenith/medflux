"""Saved what-if scenarios. Running a scenario never mutates operational inventory."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin
from app.models.network import Facility, Medicine


class SimulationScenario(CreatedAtMixin, Base):
    __tablename__ = "simulation_scenarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    donor_facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_preset: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    facility: Mapped[Facility] = relationship(foreign_keys=[facility_id], lazy="joined")
    donor_facility: Mapped[Facility | None] = relationship(foreign_keys=[donor_facility_id], lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")
