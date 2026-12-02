from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.approvals import ApprovalReceipt  # noqa: E402
from agentdsl.audit import AuditEvent  # noqa: E402
from agentdsl.execution import ActionExecutionResult, ExecutionRecord  # noqa: E402
from agentdsl.infrastructure.postgres import PostgreSQLExecutionStore  # noqa: E402

NOW = datetime(2026, 8, 20, 10, 0, tzinfo=UTC)
PLAN_HASH = "sha256:" + "a" * 64


class RecordingConnection:
    def __init__(self) -> None:
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)


class RecordingTransaction:
    def __init__(self, connection: RecordingConnection) -> None:
        self.connection = connection
        self.entered = False
        self.exited = False

    def __enter__(self):
        self.entered = True
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        self.exited = True


class RecordingEngine:
    def __init__(self) -> None:
        self.connection = RecordingConnection()
        self.transaction = RecordingTransaction(self.connection)

    def begin(self):
        return self.transaction


class PostgreSQLExecutionStoreTests(unittest.TestCase):
    def receipt(self) -> ApprovalReceipt:
        return ApprovalReceipt(
            approval_id="approval_store_001",
            challenge_id="challenge_store_001",
            plan_id="plan_store_001",
            plan_hash=PLAN_HASH,
            tenant_id="tenant_demo",
            approved_by="sub_anna_001",
            session_id="session_store_001",
            approved_at=NOW - timedelta(seconds=10),
            expires_at=NOW + timedelta(minutes=10),
            method="explicit_confirmation",
            single_use=True,
        )

    def record(self) -> ExecutionRecord:
        action = ActionExecutionResult(
            action_id="action_store_001",
            operation="calendar.create_event",
            input_hash="sha256:" + "b" * 64,
            idempotency_key="idem_store_0001",
            state="claimed",
        )
        return ExecutionRecord(
            execution_id="exec_store_001",
            plan_id="plan_store_001",
            plan_hash=PLAN_HASH,
            approval_id="approval_store_001",
            tenant_id="tenant_demo",
            actor_subject_id="sub_anna_001",
            session_id="session_store_001",
            state="unknown_outcome",
            recovery_disposition="reconciliation_required",
            created_at=NOW,
            updated_at=NOW,
            actions=(action,),
        )

    def test_reservation_uses_one_transaction_for_all_owned_rows(self) -> None:
        engine = RecordingEngine()
        store = PostgreSQLExecutionStore(engine)  # type: ignore[arg-type]
        event = AuditEvent(
            event_id="audit_store_001",
            event_type="approval.claimed",
            tenant_id="tenant_demo",
            actor_subject_id="sub_anna_001",
            occurred_at=NOW,
            correlation_id="exec_store_001",
            component="execution",
            transition="prepared_to_claimed",
        )

        store.reserve_claimed_execution(self.receipt(), self.record(), (event,))

        self.assertTrue(engine.transaction.entered)
        self.assertTrue(engine.transaction.exited)
        tables = tuple(statement.table.name for statement in engine.connection.statements)
        self.assertEqual(
            (
                "approval_receipts",
                "approval_claims",
                "execution_records",
                "execution_actions",
                "execution_idempotency_records",
                "audit_events",
            ),
            tables,
        )

    def test_rejects_non_claimed_action_before_opening_transaction(self) -> None:
        engine = RecordingEngine()
        store = PostgreSQLExecutionStore(engine)  # type: ignore[arg-type]
        action = self.record().actions[0].model_copy(update={"state": "dispatching"})
        record = self.record().model_copy(update={"actions": (action,)})

        with self.assertRaisesRegex(ValueError, "claimed actions"):
            store.reserve_claimed_execution(self.receipt(), record, ())
        self.assertFalse(engine.transaction.entered)

    def test_rejects_mismatched_approval_before_opening_transaction(self) -> None:
        engine = RecordingEngine()
        store = PostgreSQLExecutionStore(engine)  # type: ignore[arg-type]
        record = self.record().model_copy(update={"approval_id": "approval_other_001"})

        with self.assertRaisesRegex(ValueError, "approval receipt"):
            store.reserve_claimed_execution(self.receipt(), record, ())
        self.assertFalse(engine.transaction.entered)


if __name__ == "__main__":
    unittest.main()
