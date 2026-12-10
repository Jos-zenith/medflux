"""Legal ownership of facilities (compliance layer).

Stock may be rebalanced routinely only between facilities owned by the same legal entity. Every facility
therefore points at the entity that holds its licence; a facility with no recorded entity is treated as
unverifiable and cannot take part in transfers (the engine fails closed).

All identifiers seeded here are fictional placeholders: no real registration numbers are stored.
"""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.enums import EntityType, Jurisdiction


class LegalEntity(CreatedAtMixin, Base):
    __tablename__ = "legal_entities"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    entity_type: Mapped[EntityType] = mapped_column(enum_column(EntityType, "entity_type"), nullable=False)
    jurisdiction: Mapped[Jurisdiction] = mapped_column(enum_column(Jurisdiction, "jurisdiction"), nullable=False)
    # India: GST registration. Elsewhere: tax identifier. Both optional; simulated placeholders only.
    gstin: Mapped[str | None] = mapped_column(String(32))
    tax_id: Mapped[str | None] = mapped_column(String(32))
