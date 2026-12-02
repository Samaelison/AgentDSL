"""Atomic PostgreSQL reservation before the first external dispatch."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from agentdsl.approvals import ApprovalReceipt
from agentdsl.audit import AuditEvent
from agentdsl.execution import ExecutionRecord

metadata = sa.MetaData()

approval_receipts = sa.Table(
    "approval_receipts",
    metadata,
    sa.Column("approval_id", sa.String(128), primary_key=True),
    sa.Column("plan_id", sa.String(128), nullable=False),
    sa.Column("plan_hash", sa.String(71), nullable=False),
    sa.Column("tenant_id", sa.String(128), nullable=False),
    sa.Column("approved_by", sa.String(128), nullable=False),
    sa.Column("session_id", sa.String(128), nullable=False),
    sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("payload", JSONB, nullable=False),
)
approval_claims = sa.Table(
    "approval_claims",
    metadata,
    sa.Column("approval_id", sa.String(128), primary_key=True),
    sa.Column("execution_id", sa.String(128), nullable=False, unique=True),
    sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
)
execution_records = sa.Table(
    "execution_records",
    metadata,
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
)
execution_actions = sa.Table(
    "execution_actions",
    metadata,
    sa.Column("execution_id", sa.String(128), primary_key=True),
    sa.Column("action_id", sa.String(128), primary_key=True),
    sa.Column("position", sa.SmallInteger(), nullable=False),
    sa.Column("operation", sa.String(128), nullable=False),
    sa.Column("input_hash", sa.String(71), nullable=False),
    sa.Column("idempotency_key", sa.String(256), nullable=False),
    sa.Column("state", sa.String(32), nullable=False),
    sa.Column("payload", JSONB, nullable=False),
)
execution_idempotency_records = sa.Table(
    "execution_idempotency_records",
    metadata,
    sa.Column("tenant_id", sa.String(128), primary_key=True),
    sa.Column("operation", sa.String(128), primary_key=True),
    sa.Column("idempotency_key", sa.String(256), primary_key=True),
    sa.Column("input_hash", sa.String(71), nullable=False),
    sa.Column("execution_id", sa.String(128), nullable=False),
    sa.Column("action_id", sa.String(128), nullable=False),
    sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
)
audit_events = sa.Table(
    "audit_events",
    metadata,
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


class PersistenceConflict(RuntimeError):
    pass


class PostgreSQLExecutionStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def reserve_claimed_execution(
        self,
        receipt: ApprovalReceipt,
        record: ExecutionRecord,
        security_events: tuple[AuditEvent, ...],
    ) -> None:
        self._validate_reservation(receipt, record, security_events)
        try:
            with self._engine.begin() as connection:
                self._insert_receipt(connection, receipt)
                connection.execute(
                    approval_claims.insert().values(
                        approval_id=receipt.approval_id,
                        execution_id=record.execution_id,
                        claimed_at=record.created_at,
                    )
                )
                connection.execute(execution_records.insert().values(**self._record_row(record)))
                for position, action in enumerate(record.actions, start=1):
                    connection.execute(
                        execution_actions.insert().values(
                            execution_id=record.execution_id,
                            action_id=action.action_id,
                            position=position,
                            operation=action.operation,
                            input_hash=action.input_hash,
                            idempotency_key=action.idempotency_key,
                            state=action.state,
                            payload=action.model_dump(mode="json", by_alias=True),
                        )
                    )
                    connection.execute(
                        execution_idempotency_records.insert().values(
                            tenant_id=record.tenant_id,
                            operation=action.operation,
                            idempotency_key=action.idempotency_key,
                            input_hash=action.input_hash,
                            execution_id=record.execution_id,
                            action_id=action.action_id,
                            reserved_at=record.created_at,
                        )
                    )
                for event in security_events:
                    connection.execute(audit_events.insert().values(**self._audit_row(event)))
        except IntegrityError as error:
            raise PersistenceConflict(
                "approval, execution or idempotency reservation conflicts with existing state"
            ) from error

    @staticmethod
    def _validate_reservation(
        receipt: ApprovalReceipt,
        record: ExecutionRecord,
        security_events: tuple[AuditEvent, ...],
    ) -> None:
        if record.approval_id != receipt.approval_id or record.plan_hash != receipt.plan_hash:
            raise ValueError("execution record does not match approval receipt")
        if not record.actions or any(action.state != "claimed" for action in record.actions):
            raise ValueError("durable reservation requires claimed actions before dispatch")
        keys = [
            (record.tenant_id, action.operation, action.idempotency_key)
            for action in record.actions
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("execution contains duplicate idempotency scope")
        if any(event.correlation_id != record.execution_id for event in security_events):
            raise ValueError("security event correlation does not match execution")

    @staticmethod
    def _insert_receipt(connection: Any, receipt: ApprovalReceipt) -> None:
        statement = insert(approval_receipts).values(
            approval_id=receipt.approval_id,
            plan_id=receipt.plan_id,
            plan_hash=receipt.plan_hash,
            tenant_id=receipt.tenant_id,
            approved_by=receipt.approved_by,
            session_id=receipt.session_id,
            approved_at=receipt.approved_at,
            expires_at=receipt.expires_at,
            payload=receipt.model_dump(mode="json"),
        )
        connection.execute(statement.on_conflict_do_nothing(index_elements=["approval_id"]))

    @staticmethod
    def _record_row(record: ExecutionRecord) -> dict[str, object]:
        return {
            "execution_id": record.execution_id,
            "plan_id": record.plan_id,
            "plan_hash": record.plan_hash,
            "approval_id": record.approval_id,
            "tenant_id": record.tenant_id,
            "actor_subject_id": record.actor_subject_id,
            "session_id": record.session_id,
            "state": record.state,
            "recovery_disposition": record.recovery_disposition,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "payload": record.model_dump(mode="json", by_alias=True),
        }

    @staticmethod
    def _audit_row(event: AuditEvent) -> dict[str, object]:
        return event.model_dump(mode="json")
