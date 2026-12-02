from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.approvals import (
    ActionPlan,
    ActionPlanAction,
    ApprovalReceipt,
    ApprovalRejected,
    InMemoryApprovalRegistry,
    RiskDecision,
    canonical_plan_hash,
)
from agentdsl.audit import InMemoryAuditSink
from agentdsl.connectors import CanonicalToolGateway
from agentdsl.contracts import (
    OperationError,
    SessionContext,
    ValidatedOperationResult,
)
from agentdsl.execution import (
    ApprovedBatchExecutor,
    ExecutionRejected,
    ReconciliationOutcome,
)
from agentdsl.infrastructure.mock import (
    MockCalendarAdapter,
    MockConnectorError,
    MockConnectorHost,
    build_synthetic_organization,
)

NOW = datetime(2026, 8, 19, 8, 0, tzinfo=timezone.utc)


class ApprovedExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.organization = build_synthetic_organization()
        self.session = SessionContext(
            tenant_id="tenant_demo",
            subject_id="sub_anna_001",
            session_id="ses_approved_001",
            authenticated_at=NOW - timedelta(minutes=5),
            expires_at=NOW + timedelta(hours=2),
            assurance="aal1-like",
        )
        self.plan = self.make_plan()
        self.risk = RiskDecision(
            decision_id="risk_approved_001",
            plan_id=self.plan.plan_id,
            tenant_id=self.plan.tenant_id,
            actor_subject_id=self.plan.actor_subject_id,
            baseline="R2",
            risk_level="R2",
            approval_level="A1",
            modifiers=("CROSS_USER_WRITE",),
            policy_profile="tenant-default@3",
            decision="require_approval",
            evaluated_at=NOW - timedelta(seconds=30),
        )
        self.receipt = self.make_receipt(self.plan)
        self.registry = InMemoryApprovalRegistry((self.receipt,), clock=lambda: NOW)
        self.audit = InMemoryAuditSink()
        gateway = CanonicalToolGateway(
            MockConnectorHost(self.organization, clock=lambda: NOW),
            clock=lambda: NOW,
        )
        self.executor = ApprovedBatchExecutor(
            self.registry, gateway, audit=self.audit, clock=lambda: NOW
        )

    def make_plan(self) -> ActionPlan:
        actions = []
        for index, (day, participant) in enumerate(
            ((7, "sub_employee_002"), (8, "sub_employee_003")), start=1
        ):
            actions.append(
                ActionPlanAction(
                    action_id=f"act_approved_{index:03d}",
                    operation="calendar.create_event",
                    contract_version="1.0",
                    purpose="schedule_one_to_one",
                    normalized_input={
                        "participant_subject_ids": [participant],
                        "title": "One-to-one",
                        "starts_at": f"2027-09-{day:02d}T09:00:00+02:00",
                        "ends_at": f"2027-09-{day:02d}T09:45:00+02:00",
                        "time_zone": "Europe/Berlin",
                        "idempotency_key": f"idem_approved_{index:04d}",
                    },
                    target_snapshot={"calendar_version": "synthetic-1"},
                )
            )
        return ActionPlan(
            plan_id="plan_approved_001",
            tenant_id="tenant_demo",
            actor_subject_id="sub_anna_001",
            session_id="ses_approved_001",
            chat_id="chat_approved_001",
            task_id="task_approved_001",
            capability_id="calendar.one-to-one-scheduling",
            capability_version="0.1.0",
            actions=tuple(actions),
            created_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(minutes=9),
        )

    @staticmethod
    def make_receipt(plan: ActionPlan, **updates) -> ApprovalReceipt:
        values = {
            "approval_id": "approval_approved_001",
            "challenge_id": "challenge_approved_001",
            "plan_id": plan.plan_id,
            "plan_hash": canonical_plan_hash(plan),
            "tenant_id": plan.tenant_id,
            "approved_by": plan.actor_subject_id,
            "session_id": plan.session_id,
            "approved_at": NOW - timedelta(seconds=10),
            "expires_at": NOW + timedelta(minutes=9),
            "method": "explicit_confirmation",
            "single_use": True,
        }
        values.update(updates)
        return ApprovalReceipt(**values)

    def test_approved_batch_executes_and_recovery_does_not_repeat_it(self) -> None:
        record = self.executor.execute(
            "exec_approved_001",
            self.session,
            self.plan,
            self.risk,
            self.receipt.approval_id,
        )
        replay = self.executor.execute(
            "exec_approved_001",
            self.session,
            self.plan,
            self.risk,
            self.receipt.approval_id,
        )
        self.assertEqual("completed", record.state)
        self.assertEqual(2, len(record.actions))
        self.assertTrue(all(action.state == "succeeded" for action in record.actions))
        self.assertEqual(record, replay)
        self.assertEqual(2, len(self.organization.idempotency_records))
        self.assertEqual(
            ("claimed", "dispatching", "succeeded"),
            tuple(
                [record.actions[0].transitions[0].to_state]
                + [item.to_state for item in record.actions[0].transitions[1:]]
            ),
        )
        self.assertEqual(1, len(record.actions[0].attempts))
        self.assertEqual("confirmed_received", record.actions[0].attempts[0].delivery_status)
        event_types = tuple(event.event_type for event in self.audit.events)
        self.assertIn("approval.claimed", event_types)
        self.assertEqual(2, event_types.count("action.succeeded"))

    def test_runtime_hash_matches_machine_readable_contract_example(self) -> None:
        example_path = (
            ROOT
            / "docs"
            / "04-specifications"
            / "examples"
            / "v1"
            / "approval-examples.json"
        )
        example = json.loads(example_path.read_text(encoding="utf-8"))
        plan = ActionPlan.model_validate(example["action_plan"])
        self.assertEqual(
            example["approval_receipt"]["plan_hash"], canonical_plan_hash(plan)
        )

    def test_changed_plan_is_rejected_before_any_mutation(self) -> None:
        changed_action = self.plan.actions[0].model_copy(
            update={
                "normalized_input": {
                    **self.plan.actions[0].normalized_input,
                    "title": "Changed after approval",
                }
            }
        )
        changed_plan = self.plan.model_copy(
            update={"actions": (changed_action, *self.plan.actions[1:])}
        )
        with self.assertRaisesRegex(ApprovalRejected, "canonical plan hash"):
            self.executor.execute(
                "exec_changed_001",
                self.session,
                changed_plan,
                self.risk,
                self.receipt.approval_id,
            )
        self.assertEqual({}, self.organization.idempotency_records)

    def test_wrong_actor_and_session_are_rejected(self) -> None:
        wrong_actor = self.session.model_copy(update={"subject_id": "sub_employee_002"})
        with self.assertRaisesRegex(ApprovalRejected, "actor mismatch"):
            self.executor.execute(
                "exec_actor_001", wrong_actor, self.plan, self.risk, self.receipt.approval_id
            )
        wrong_session = self.session.model_copy(update={"session_id": "ses_other_001"})
        with self.assertRaisesRegex(ApprovalRejected, "session mismatch"):
            self.executor.execute(
                "exec_session_001", wrong_session, self.plan, self.risk, self.receipt.approval_id
            )

    def test_expired_receipt_is_rejected(self) -> None:
        expired = self.make_receipt(
            self.plan,
            approval_id="approval_expired_001",
            approved_at=NOW - timedelta(minutes=11),
            expires_at=NOW - timedelta(minutes=1),
        )
        registry = InMemoryApprovalRegistry((expired,), clock=lambda: NOW)
        with self.assertRaisesRegex(ApprovalRejected, "expired"):
            registry.claim(
                expired.approval_id,
                self.plan,
                self.risk,
                self.session,
                "exec_expired_001",
            )

    def test_receipt_cannot_be_consumed_by_another_execution(self) -> None:
        self.executor.execute(
            "exec_first_001", self.session, self.plan, self.risk, self.receipt.approval_id
        )
        with self.assertRaisesRegex(ApprovalRejected, "already consumed"):
            self.executor.execute(
                "exec_second_001",
                self.session,
                self.plan,
                self.risk,
                self.receipt.approval_id,
            )

    def test_execution_id_cannot_be_rebound(self) -> None:
        self.executor.execute(
            "exec_bound_001", self.session, self.plan, self.risk, self.receipt.approval_id
        )
        with self.assertRaisesRegex(ExecutionRejected, "another plan"):
            self.executor.execute(
                "exec_bound_001",
                self.session,
                self.plan.model_copy(update={"plan_id": "plan_other_001"}),
                self.risk,
                self.receipt.approval_id,
            )

    def test_partial_failure_is_reported_without_rolling_back_success(self) -> None:
        class PartialGateway:
            calls = 0

            def invoke(inner_self, session, invocation):
                inner_self.calls += 1
                if inner_self.calls == 1:
                    return ValidatedOperationResult(
                        invocation_id=invocation.invocation_id,
                        status="succeeded",
                        data={"event_id": "evt_partial_001"},
                        source_system="mock-calendar",
                        observed_at=NOW,
                    )
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="failed",
                    error=OperationError(
                        code="CALENDAR_CONFLICT",
                        category="conflict",
                        safe_message="Интервал уже занят.",
                    ),
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        registry = InMemoryApprovalRegistry((self.receipt,), clock=lambda: NOW)
        executor = ApprovedBatchExecutor(registry, PartialGateway(), clock=lambda: NOW)
        record = executor.execute(
            "exec_partial_001", self.session, self.plan, self.risk, self.receipt.approval_id
        )
        self.assertEqual("partially_completed", record.state)
        self.assertEqual(
            "separate_compensation_plan_required", record.recovery_disposition
        )
        self.assertEqual(("succeeded", "failed"), tuple(a.state for a in record.actions))

    def test_controlled_retry_reuses_approved_input_and_idempotency_key(self) -> None:
        class RetryGateway:
            calls = 0
            idempotency_keys = []

            def invoke(inner_self, session, invocation):
                inner_self.calls += 1
                inner_self.idempotency_keys.append(invocation.input["idempotency_key"])
                if inner_self.calls == 1:
                    return ValidatedOperationResult(
                        invocation_id=invocation.invocation_id,
                        status="failed",
                        error=OperationError(
                            code="CONNECTOR_UNAVAILABLE",
                            category="transient",
                            safe_message="Connector temporarily unavailable.",
                            retryable=True,
                        ),
                        source_system="mock-calendar",
                        observed_at=NOW,
                    )
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="succeeded",
                    data={"event_id": "evt_retry_001"},
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        gateway = RetryGateway()
        one_action_plan = self.plan.model_copy(update={"actions": (self.plan.actions[0],)})
        receipt = self.make_receipt(one_action_plan)
        executor = ApprovedBatchExecutor(
            InMemoryApprovalRegistry((receipt,), clock=lambda: NOW), gateway, clock=lambda: NOW
        )
        initial = executor.execute(
            "exec_retry_001", self.session, one_action_plan, self.risk, receipt.approval_id
        )
        retried = executor.retry_failed(
            "exec_retry_001",
            self.plan.actions[0].action_id,
            self.session,
            one_action_plan,
            self.risk,
        )

        self.assertTrue(initial.actions[0].retryable)
        self.assertEqual("completed", retried.state)
        self.assertEqual((1, 2), tuple(item.number for item in retried.actions[0].attempts))
        self.assertEqual(1, len(set(gateway.idempotency_keys)))
        self.assertEqual("succeeded", retried.actions[0].state)

    def test_controlled_retry_rejects_definite_non_retryable_failure(self) -> None:
        class FailedGateway:
            def invoke(inner_self, session, invocation):
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="failed",
                    error=OperationError(
                        code="CALENDAR_CONFLICT",
                        category="conflict",
                        safe_message="Interval is occupied.",
                        retryable=False,
                    ),
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        one_action_plan = self.plan.model_copy(update={"actions": (self.plan.actions[0],)})
        receipt = self.make_receipt(one_action_plan)
        executor = ApprovedBatchExecutor(
            InMemoryApprovalRegistry((receipt,), clock=lambda: NOW),
            FailedGateway(),
            clock=lambda: NOW,
        )
        executor.execute(
            "exec_no_retry_001", self.session, one_action_plan, self.risk, receipt.approval_id
        )
        with self.assertRaisesRegex(ExecutionRejected, "definite retryable"):
            executor.retry_failed(
                "exec_no_retry_001",
                self.plan.actions[0].action_id,
                self.session,
                one_action_plan,
                self.risk,
            )

    def test_unknown_outcome_stops_remaining_batch_items(self) -> None:
        class UnknownGateway:
            calls = 0

            def invoke(inner_self, session, invocation):
                inner_self.calls += 1
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="unknown_outcome",
                    error=OperationError(
                        code="CONNECTOR_TIMEOUT",
                        category="unknown_outcome",
                        safe_message="Результат операции пока неизвестен.",
                    ),
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        gateway = UnknownGateway()
        registry = InMemoryApprovalRegistry((self.receipt,), clock=lambda: NOW)
        executor = ApprovedBatchExecutor(registry, gateway, clock=lambda: NOW)
        record = executor.execute(
            "exec_unknown_001", self.session, self.plan, self.risk, self.receipt.approval_id
        )
        self.assertEqual("unknown_outcome", record.state)
        self.assertEqual("reconciliation_required", record.recovery_disposition)
        self.assertEqual(2, len(record.actions))
        self.assertEqual("claimed", record.actions[1].state)
        self.assertEqual(1, gateway.calls)

    def test_reconciliation_resolves_unknown_with_provenance(self) -> None:
        class UnknownGateway:
            def invoke(inner_self, session, invocation):
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="unknown_outcome",
                    error=OperationError(
                        code="CONNECTOR_TIMEOUT",
                        category="unknown_outcome",
                        safe_message="Результат операции пока неизвестен.",
                    ),
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        class Resolver:
            def resolve(inner_self, execution_id, action, session):
                return ReconciliationOutcome(
                    status="succeeded",
                    observed_at=NOW + timedelta(seconds=30),
                    provenance="idempotency_status:mock-calendar",
                    result_reference="event:evt_reconciled_001",
                )

        one_action_plan = self.plan.model_copy(update={"actions": (self.plan.actions[0],)})
        receipt = self.make_receipt(one_action_plan)
        executor = ApprovedBatchExecutor(
            InMemoryApprovalRegistry((receipt,), clock=lambda: NOW),
            UnknownGateway(),
            clock=lambda: NOW,
        )
        executor.execute(
            "exec_reconcile_001", self.session, one_action_plan, self.risk, receipt.approval_id
        )
        record = executor.reconcile("exec_reconcile_001", self.session, Resolver())

        self.assertEqual("completed", record.state)
        self.assertEqual("succeeded", record.actions[0].state)
        self.assertEqual(
            "idempotency_status:mock-calendar",
            record.actions[0].reconciliation_provenance,
        )

    def test_reconciliation_deadline_requires_manual_attention(self) -> None:
        class UnknownGateway:
            def invoke(inner_self, session, invocation):
                return ValidatedOperationResult(
                    invocation_id=invocation.invocation_id,
                    status="unknown_outcome",
                    error=OperationError(
                        code="CONNECTOR_TIMEOUT",
                        category="unknown_outcome",
                        safe_message="Результат операции пока неизвестен.",
                    ),
                    source_system="mock-calendar",
                    observed_at=NOW,
                )

        class Resolver:
            def resolve(inner_self, execution_id, action, session):
                return ReconciliationOutcome(
                    status="unresolved",
                    observed_at=NOW + timedelta(minutes=2),
                    provenance="read_back:no_conclusive_match",
                )

        current = [NOW]
        one_action_plan = self.plan.model_copy(update={"actions": (self.plan.actions[0],)})
        receipt = self.make_receipt(one_action_plan)
        executor = ApprovedBatchExecutor(
            InMemoryApprovalRegistry((receipt,), clock=lambda: current[0]),
            UnknownGateway(),
            clock=lambda: current[0],
        )
        executor.execute(
            "exec_manual_001", self.session, one_action_plan, self.risk, receipt.approval_id
        )
        current[0] = NOW + timedelta(minutes=2)
        record = executor.reconcile("exec_manual_001", self.session, Resolver())

        self.assertEqual("manual_attention", record.state)
        self.assertEqual("manual_attention_required", record.recovery_disposition)
        self.assertEqual("manual_attention", record.actions[0].state)

    def test_approved_atomic_replacement_preserves_slot_and_updates_attendees(self) -> None:
        calendar = MockCalendarAdapter(self.organization)
        created = calendar.create_event(
            self.session,
            ("sub_employee_004",),
            "One-to-one отдел A",
            datetime.fromisoformat("2027-09-09T09:00:00+02:00"),
            datetime.fromisoformat("2027-09-09T09:45:00+02:00"),
            "idem_replacement_seed_001",
        )
        original = self.organization.events_by_id[created.event_id]
        replacement_action = ActionPlanAction(
            action_id="act_replacement_001",
            operation="calendar.replace_event",
            contract_version="1.0",
            purpose="replace_one_to_one_department",
            normalized_input={
                "event_id": created.event_id,
                "expected_event_version": original.version,
                "participant_subject_ids": ["sub_employee_021"],
                "title": "One-to-one отдел C",
                "idempotency_key": "idem_replacement_0001",
            },
            target_snapshot={
                "event_id": created.event_id,
                "event_version": original.version,
            },
        )
        plan = self.plan.model_copy(
            update={
                "plan_id": "plan_replacement_001",
                "actions": (replacement_action,),
            }
        )
        risk = self.risk.model_copy(
            update={"decision_id": "risk_replacement_001", "plan_id": plan.plan_id}
        )
        receipt = self.make_receipt(
            plan,
            approval_id="approval_replacement_001",
            challenge_id="challenge_replacement_001",
        )
        registry = InMemoryApprovalRegistry((receipt,), clock=lambda: NOW)
        gateway = CanonicalToolGateway(
            MockConnectorHost(self.organization, clock=lambda: NOW), clock=lambda: NOW
        )
        executor = ApprovedBatchExecutor(registry, gateway, clock=lambda: NOW)
        record = executor.execute(
            "exec_replacement_001", self.session, plan, risk, receipt.approval_id
        )
        updated = self.organization.events_by_id[created.event_id]
        self.assertEqual("completed", record.state)
        self.assertEqual(original.starts_at, updated.starts_at)
        self.assertEqual(original.ends_at, updated.ends_at)
        self.assertNotIn("sub_employee_004", updated.participant_subject_ids)
        self.assertIn("sub_employee_021", updated.participant_subject_ids)
        self.assertEqual("v2", updated.version)

        with self.assertRaisesRegex(MockConnectorError, "изменилось"):
            calendar.replace_event(
                self.session,
                created.event_id,
                "v1",
                ("sub_employee_022",),
                "idem_replacement_stale_001",
            )


if __name__ == "__main__":
    unittest.main()
