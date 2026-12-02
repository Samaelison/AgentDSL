"""Create approval, execution, idempotency and audit foundation."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260820_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "approval_receipts",
        sa.Column("approval_id", sa.String(128), primary_key=True),
        sa.Column("plan_id", sa.String(128), nullable=False),
        sa.Column("plan_hash", sa.String(71), nullable=False),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("approved_by", sa.String(128), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.CheckConstraint("expires_at > approved_at", name="ck_approval_receipt_lifetime"),
        sa.CheckConstraint("plan_hash ~ '^sha256:[0-9a-f]{64}$'", name="ck_approval_plan_hash"),
    )
    op.create_table(
        "approval_claims",
        sa.Column("approval_id", sa.String(128), primary_key=True),
        sa.Column("execution_id", sa.String(128), nullable=False, unique=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["approval_id"], ["approval_receipts.approval_id"]),
    )
    op.create_table(
        "execution_records",
        sa.Column("execution_id", sa.String(128), primary_key=True),
        sa.Column("plan_id", sa.String(128), nullable=False),
        sa.Column("plan_hash", sa.String(71), nullable=False),
        sa.Column("approval_id", sa.String(128), nullable=False),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("actor_subject_id", sa.String(128), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("recovery_disposition", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.ForeignKeyConstraint(["approval_id"], ["approval_claims.approval_id"]),
        sa.CheckConstraint("updated_at >= created_at", name="ck_execution_record_chronology"),
    )
    op.create_table(
        "execution_actions",
        sa.Column("execution_id", sa.String(128), nullable=False),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("operation", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(71), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("execution_id", "action_id"),
        sa.UniqueConstraint("execution_id", "position", name="uq_execution_action_position"),
        sa.ForeignKeyConstraint(["execution_id"], ["execution_records.execution_id"]),
    )
    op.create_table(
        "execution_attempts",
        sa.Column("attempt_id", sa.String(128), primary_key=True),
        sa.Column("execution_id", sa.String(128), nullable=False),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("number", sa.SmallInteger(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("delivery_status", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.UniqueConstraint(
            "execution_id", "action_id", "number", name="uq_execution_attempt_number"
        ),
        sa.ForeignKeyConstraint(
            ["execution_id", "action_id"],
            ["execution_actions.execution_id", "execution_actions.action_id"],
        ),
    )
    op.create_table(
        "execution_idempotency_records",
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("input_hash", sa.String(71), nullable=False),
        sa.Column("execution_id", sa.String(128), nullable=False),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "operation", "idempotency_key"),
        sa.ForeignKeyConstraint(
            ["execution_id", "action_id"],
            ["execution_actions.execution_id", "execution_actions.action_id"],
        ),
    )
    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(128), primary_key=True),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("actor_subject_id", sa.String(128)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correlation_id", sa.String(128), nullable=False),
        sa.Column("component", sa.String(128), nullable=False),
        sa.Column("transition", sa.String(128)),
        sa.Column("metadata", JSONB, nullable=False),
    )
    op.create_index("ix_audit_tenant_occurred", "audit_events", ["tenant_id", "occurred_at"])
    op.create_index("ix_audit_correlation", "audit_events", ["correlation_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_correlation", table_name="audit_events")
    op.drop_index("ix_audit_tenant_occurred", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_table("execution_idempotency_records")
    op.drop_table("execution_attempts")
    op.drop_table("execution_actions")
    op.drop_table("execution_records")
    op.drop_table("approval_claims")
    op.drop_table("approval_receipts")
