"""Inter-facility transfer proposals and their batch-level items."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.enums import LegalityMode, TransferMode, TransferStatus
from app.models.inventory import InventoryBatch
from app.models.network import Facility, Medicine


class TransferProposal(CreatedAtMixin, Base):
    __tablename__ = "transfer_proposals"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("source_facility_id <> destination_facility_id", name="distinct_facilities"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_no: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    recommendation_id: Mapped[int | None] = mapped_column(ForeignKey("recommendations.id"))
    source_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False, index=True)
    destination_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    mode: Mapped[TransferMode] = mapped_column(enum_column(TransferMode, "transfer_mode"), nullable=False)
    status: Mapped[TransferStatus] = mapped_column(
        enum_column(TransferStatus, "transfer_status"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Set by the engine when the proposal is created. NULL only for records that pre-date the legality check.
    legality_mode: Mapped[LegalityMode | None] = mapped_column(enum_column(LegalityMode, "legality_mode"))
    transit_days: Mapped[int] = mapped_column(Integer, nullable=False)
    transport_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    expected_arrival_date: Mapped[date | None] = mapped_column(Date)
    # Constraint validation captured when the proposal was created, and again at approval.
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    approval_validation: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Closed-loop result: network state before and after completion.
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(String(500))
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    source_facility: Mapped[Facility] = relationship(foreign_keys=[source_facility_id], lazy="joined")
    destination_facility: Mapped[Facility] = relationship(foreign_keys=[destination_facility_id], lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")
    items: Mapped[list[TransferItem]] = relationship(
        back_populates="proposal", lazy="selectin", cascade="all, delete-orphan", order_by="TransferItem.id"
    )

    __mapper_args__ = {"version_id_col": version}


class TransferItem(Base):
    __tablename__ = "transfer_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("transfer_proposals.id"), nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    destination_batch_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_batches.id"))

    proposal: Mapped[TransferProposal] = relationship(back_populates="items")
    batch: Mapped[InventoryBatch] = relationship(foreign_keys=[batch_id], lazy="joined")
