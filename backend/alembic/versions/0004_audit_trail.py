"""add append-only investigation audit events

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
derives_from: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "investigation_audit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "investigation_id",
            sa.Integer(),
            sa.ForeignKey("investigations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("previous_hash", sa.String(length=64), nullable=True),
        sa.Column("event_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_investigation_audit_events_investigation_id_id",
        "investigation_audit_events",
        ["investigation_id", "id"],
    )
    op.create_index("ix_investigation_audit_events_evidence_id", "investigation_audit_events", ["evidence_id"])


def downgrade() -> None:
    op.drop_index("ix_investigation_audit_events_evidence_id", table_name="investigation_audit_events")
    op.drop_index("ix_investigation_audit_events_investigation_id_id", table_name="investigation_audit_events")
    op.drop_table("investigation_audit_events")
