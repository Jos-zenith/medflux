"""Legal entities and facility ownership (compliance layer).

Adds the owner of each facility's stock so the redistribution engine can tell routine rebalancing (same
legal entity) from cross-entity movement (not permitted without a patient-specific request).

* ``legal_entities``: one row per owner.
* ``facilities``: ``legal_entity_id`` (nullable FK), ``drug_licence_no``, ``district``.
* ``transfer_proposals``: ``legality_mode`` recording the engine's verdict when the proposal was created.

Every new column is nullable, so existing rows and code keep working. Existing facilities are NOT assigned
an owner here: asserting that they share one would be a legal claim the migration cannot know. Until an
administrator records ownership (or the dataset is re-seeded), the engine fails closed and proposes no
transfers for those facilities.

Revision ID: 0003
Revises: 0002
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ENTITY_TYPES = ("GOVT_NETWORK", "PRIVATE_GROUP", "INDEPENDENT")
JURISDICTIONS = ("IN", "US")
LEGALITY_MODES = ("SAME_ENTITY", "CROSS_ENTITY_PATIENT", "CROSS_ENTITY_BLOCKED")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.create_table(
        "legal_entities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("jurisdiction", sa.String(length=32), nullable=False),
        sa.Column("gstin", sa.String(length=32), nullable=True),
        sa.Column("tax_id", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_entities")),
        sa.UniqueConstraint("name", name=op.f("uq_legal_entities_name")),
        sa.CheckConstraint(_in("entity_type", ENTITY_TYPES), name=op.f("ck_legal_entities_entity_type")),
        sa.CheckConstraint(_in("jurisdiction", JURISDICTIONS), name=op.f("ck_legal_entities_jurisdiction")),
    )

    op.add_column("facilities", sa.Column("legal_entity_id", sa.Integer(), nullable=True))
    op.add_column("facilities", sa.Column("drug_licence_no", sa.String(length=40), nullable=True))
    op.add_column("facilities", sa.Column("district", sa.String(length=80), nullable=True))
    op.create_foreign_key(
        op.f("fk_facilities_legal_entity_id_legal_entities"), "facilities", "legal_entities", ["legal_entity_id"], ["id"]
    )
    op.create_index(op.f("ix_facilities_legal_entity_id"), "facilities", ["legal_entity_id"])

    op.add_column("transfer_proposals", sa.Column("legality_mode", sa.String(length=32), nullable=True))
    op.create_check_constraint(
        op.f("ck_transfer_proposals_legality_mode"), "transfer_proposals", _in("legality_mode", LEGALITY_MODES)
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_transfer_proposals_legality_mode"), "transfer_proposals", type_="check")
    op.drop_column("transfer_proposals", "legality_mode")
    op.drop_index(op.f("ix_facilities_legal_entity_id"), table_name="facilities")
    op.drop_constraint(op.f("fk_facilities_legal_entity_id_legal_entities"), "facilities", type_="foreignkey")
    op.drop_column("facilities", "district")
    op.drop_column("facilities", "drug_licence_no")
    op.drop_column("facilities", "legal_entity_id")
    op.drop_table("legal_entities")
