"""Facilities, medicine catalogue, suppliers and per-facility stock policies."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.compliance import LegalEntity
from app.models.enums import FacilityType, StorageRequirement


class Facility(CreatedAtMixin, Base):
    __tablename__ = "facilities"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    type: Mapped[FacilityType] = mapped_column(enum_column(FacilityType, "facility_type"), nullable=False)
    region: Mapped[str] = mapped_column(String(80), nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    has_cold_chain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Compliance: who legally owns this facility's stock. NULL = not recorded, which blocks transfers.
    legal_entity_id: Mapped[int | None] = mapped_column(ForeignKey("legal_entities.id"), index=True)
    drug_licence_no: Mapped[str | None] = mapped_column(String(40))
    district: Mapped[str | None] = mapped_column(String(80))

    legal_entity: Mapped[LegalEntity | None] = relationship(lazy="joined")

    @property
    def legal_entity_name(self) -> str | None:
        return self.legal_entity.name if self.legal_entity else None


class Medicine(CreatedAtMixin, Base):
    __tablename__ = "medicines"
    __table_args__ = (
        UniqueConstraint("generic_name", "strength", "dosage_form"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    generic_name: Mapped[str] = mapped_column(String(120), nullable=False)
    strength: Mapped[str] = mapped_column(String(60), nullable=False)
    dosage_form: Mapped[str] = mapped_column(String(60), nullable=False)
    unit: Mapped[str] = mapped_column(String(40), nullable=False)
    storage_requirement: Mapped[StorageRequirement] = mapped_column(
        enum_column(StorageRequirement, "storage_requirement"), nullable=False
    )
    therapeutic_class: Mapped[str] = mapped_column(String(80), nullable=False)
    is_essential: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    @property
    def display_name(self) -> str:
        return f"{self.generic_name} {self.strength} {self.dosage_form}"


class Supplier(CreatedAtMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("lead_time_days > 0", name="lead_time_positive"),
        CheckConstraint("on_time_rate >= 0 AND on_time_rate <= 1", name="on_time_rate_ratio"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    lead_time_variability_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    on_time_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)


class StockPolicy(Base):
    """Formulary entry: a facility stocks a medicine under this replenishment policy."""

    __tablename__ = "stock_policies"
    __table_args__ = (
        UniqueConstraint("facility_id", "medicine_id"),
        CheckConstraint("safety_stock >= 0", name="safety_stock_non_negative"),
        CheckConstraint("review_period_days > 0", name="review_period_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False, index=True)
    safety_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    review_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), nullable=False)

    supplier: Mapped[Supplier] = relationship(lazy="joined")
