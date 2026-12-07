"""Batch-level inventory, the append-only stock ledger, reservations and consumption history."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.enums import ConsumptionSource, MovementType, ReservationKind, ReservationStatus
from app.models.network import Facility, Medicine


class InventoryBatch(CreatedAtMixin, Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("facility_id", "medicine_id", "batch_no"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
        CheckConstraint("expiry_date > manufacturing_date", name="expiry_after_manufacture"),
        Index("ix_inventory_batches_facility_medicine", "facility_id", "medicine_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(40), nullable=False)
    manufacturing_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    storage_location: Mapped[str] = mapped_column(String(80), nullable=False, default="Main store")
    source_batch_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_batches.id"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    facility: Mapped[Facility] = relationship(lazy="joined")
    medicine: Mapped[Medicine] = relationship(lazy="joined")

    __mapper_args__ = {"version_id_col": version}


class StockMovement(Base):
    """Append-only ledger. A PostgreSQL trigger rejects UPDATE and DELETE on this table."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("quantity <> 0", name="quantity_non_zero"),
        CheckConstraint("balance_after >= 0", name="balance_non_negative"),
        Index("ix_stock_movements_facility_medicine", "facility_id", "medicine_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id"), nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    movement_type: Mapped[MovementType] = mapped_column(enum_column(MovementType, "movement_type"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    performed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    batch: Mapped[InventoryBatch] = relationship(lazy="joined")


class StockReservation(CreatedAtMixin, Base):
    """Stock set aside but still physically present. Kept separate from the physical quantity."""

    __tablename__ = "stock_reservations"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id"), nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[ReservationKind] = mapped_column(enum_column(ReservationKind, "reservation_kind"), nullable=False)
    status: Mapped[ReservationStatus] = mapped_column(
        enum_column(ReservationStatus, "reservation_status"), nullable=False, index=True
    )
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConsumptionRecord(Base):
    """Daily dispensed quantity per facility and medicine (the demand history)."""

    __tablename__ = "consumption_records"
    __table_args__ = (
        UniqueConstraint("facility_id", "medicine_id", "date"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[ConsumptionSource] = mapped_column(
        enum_column(ConsumptionSource, "consumption_source"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
