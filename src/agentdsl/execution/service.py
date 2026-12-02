"""Sequential trusted execution with explicit states and append-only audit."""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from agentdsl.approvals import ActionPlan, ApprovalApplication, RiskDecision, canonical_plan_hash
from agentdsl.audit import AuditEvent, AuditSink
from agentdsl.connectors import ToolGateway
from agentdsl.contracts import AuthorizedInvocation, SessionContext

from .public import (
    ActionExecutionResult,
    ExecutionAttempt,
    ExecutionRecord,
    ReconciliationResolver,
    StateTransition,
)


class ExecutionRejected(RuntimeError):
    pass


def canonical_input_hash(value: dict[str, object]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


class ApprovedBatchExecutor:
    SUPPORTED_MUTATIONS = {"calendar.create_event", "calendar.replace_event"}
    RECONCILIATION_DEADLINE = timedelta(minutes=2)
    MAX_RETRIES = 2

    def __init__(
        self,
        approvals: ApprovalApplication,
        gateway: ToolGateway,
        *,
        audit: AuditSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._approvals = approvals
        self._gateway = gateway
        self._audit_sink = audit
        self._clock = clock or (lambda: datetime.now(UTC))
        self._records: dict[str, ExecutionRecord] = {}
        self._deadlines: dict[str, datetime] = {}
        self._audit_sequence = 0

    def execute(
        self,
        execution_id: str,
        session: SessionContext,
        plan: ActionPlan,
        risk: RiskDecision,
        approval_id: str,
    ) -> ExecutionRecord:
        existing = self._records.get(execution_id)
        if existing is not None:
            if existing.plan_id != plan.plan_id or existing.approval_id != approval_id:
                raise ExecutionRejected("execution id is already bound to another plan")
            return existing
        self._preflight(plan)

        started_at = self._clock()
        self._audit(
            "execution.created", execution_id, session, "created", {"plan_id": plan.plan_id}
        )
        receipt = self._approvals.claim(approval_id, plan, risk, session, execution_id)
        claimed_at = self._clock()
        self._audit(
            "approval.claimed",
            execution_id,
            session,
            "prepared_to_claimed",
            {"approval_id": receipt.approval_id},
        )
        records = [self._claimed_record(action, claimed_at) for action in plan.actions]

        for index, action in enumerate(plan.actions, start=1):
            dispatch_at = self._clock()
            current = records[index - 1]
            records[index - 1] = current.model_copy(
                update={
                    "state": "dispatching",
                    "transitions": (
                        *current.transitions,
                        self._transition(
                            "claimed", "dispatching", dispatch_at, "CONNECTOR_DISPATCH"
                        ),
                    ),
                }
            )
            self._audit(
                "action.dispatching",
                execution_id,
                session,
                "claimed_to_dispatching",
                {"action_id": action.action_id, "operation": action.operation},
            )
            result = self._gateway.invoke(
                session,
                AuthorizedInvocation(
                    invocation_id=f"inv_{execution_id.removeprefix('exec_')}_{index:03d}",
                    execution_id=execution_id,
                    tenant_id=session.tenant_id,
                    subject_id=session.subject_id,
                    operation_id=action.operation,
                    contract_version=action.contract_version,
                    policy_decision_id=risk.decision_id,
                    approval_receipt_id=receipt.approval_id,
                    purpose=action.purpose,
                    deadline=min(plan.expires_at, receipt.expires_at, session.expires_at),
                    input=action.normalized_input,
                ),
            )
            finished_at = self._clock()
            state = self._action_state(result.status)
            result_reference = None
            if result.data is not None and isinstance(result.data.get("event_id"), str):
                result_reference = f"event:{result.data['event_id']}"
            error_code = result.error.code if result.error else None
            retryable = bool(result.error and result.error.retryable)
            attempt = ExecutionAttempt(
                attempt_id=f"attempt_{execution_id.removeprefix('exec_')}_{index:03d}",
                number=1,
                connector_id=result.source_system,
                connector_version="0.1.0",
                started_at=dispatch_at,
                finished_at=finished_at,
                delivery_status="unknown" if state == "unknown_outcome" else "confirmed_received",
                result_reference=result_reference,
                error_code=error_code,
            )
            reason = {
                "succeeded": "RESULT_VALIDATED",
                "failed": "DEFINITE_FAILURE",
                "unknown_outcome": "OUTCOME_UNRESOLVED",
            }[state]
            current = records[index - 1]
            records[index - 1] = current.model_copy(
                update={
                    "state": state,
                    "transitions": (
                        *current.transitions,
                        self._transition("dispatching", state, finished_at, reason),
                    ),
                    "attempts": (attempt,),
                    "result_reference": result_reference,
                    "error_code": error_code,
                    "retryable": retryable,
                }
            )
            suffix = {
                "succeeded": "succeeded",
                "failed": "failed",
                "unknown_outcome": "unknown",
            }[state]
            metadata = {"action_id": action.action_id, "operation": action.operation}
            if error_code:
                metadata["error_code"] = error_code
            self._audit(
                f"action.{suffix}",
                execution_id,
                session,
                f"dispatching_to_{state}",
                metadata,
            )
            if state == "unknown_outcome":
                break

        finished_at = self._clock()
        actions = tuple(records)
        aggregate_state = self._aggregate(actions)
        record = ExecutionRecord(
            execution_id=execution_id,
            plan_id=plan.plan_id,
            plan_hash=canonical_plan_hash(plan),
            approval_id=receipt.approval_id,
            tenant_id=session.tenant_id,
            actor_subject_id=session.subject_id,
            session_id=session.session_id,
            state=aggregate_state,
            recovery_disposition=self._recovery_disposition(aggregate_state),
            created_at=started_at,
            updated_at=finished_at,
            actions=actions,
        )
        self._records[execution_id] = record
        self._deadlines[execution_id] = min(
            plan.expires_at, receipt.expires_at, session.expires_at
        )
        self._audit(
            "execution.state_changed",
            execution_id,
            session,
            f"executing_to_{record.state}",
            {"state": record.state},
        )
        return record

    def retry_failed(
        self,
        execution_id: str,
        action_id: str,
        session: SessionContext,
        plan: ActionPlan,
        risk: RiskDecision,
    ) -> ExecutionRecord:
        record = self._records.get(execution_id)
        if record is None:
            raise ExecutionRejected("execution record was not found")
        if canonical_plan_hash(plan) != record.plan_hash or plan.plan_id != record.plan_id:
            raise ExecutionRejected("retry plan does not match the approved immutable plan")
        identity = (record.tenant_id, record.actor_subject_id, record.session_id)
        if identity != (session.tenant_id, session.subject_id, session.session_id):
            raise ExecutionRejected("retry session does not match execution identity")
        if risk.plan_id != plan.plan_id or risk.tenant_id != session.tenant_id:
            raise ExecutionRejected("retry risk decision does not match execution context")
        now = self._clock()
        if now >= self._deadlines[execution_id] or now >= session.expires_at:
            raise ExecutionRejected("retry deadline has expired")

        action_index = next(
            (index for index, item in enumerate(record.actions) if item.action_id == action_id),
            None,
        )
        if action_index is None:
            raise ExecutionRejected("retry action was not found")
        current = record.actions[action_index]
        if current.state != "failed" or not current.retryable:
            raise ExecutionRejected("only definite retryable failures may be retried")
        if len(current.attempts) - 1 >= self.MAX_RETRIES:
            raise ExecutionRejected("retry limit has been reached")

        approved_action = next(action for action in plan.actions if action.action_id == action_id)
        if canonical_input_hash(approved_action.normalized_input) != current.input_hash:
            raise ExecutionRejected("retry input differs from the approved action")
        attempt_number = len(current.attempts) + 1
        dispatching = current.model_copy(
            update={
                "state": "dispatching",
                "transitions": (
                    *current.transitions,
                    self._transition("failed", "dispatching", now, "CONTROLLED_RETRY"),
                ),
            }
        )
        self._audit(
            "action.retrying",
            execution_id,
            session,
            "failed_to_dispatching",
            {"action_id": action_id, "attempt_number": attempt_number},
        )
        result = self._gateway.invoke(
            session,
            AuthorizedInvocation(
                invocation_id=(
                    f"inv_{execution_id.removeprefix('exec_')}_{action_index + 1:03d}"
                    f"_retry_{attempt_number:02d}"
                ),
                execution_id=execution_id,
                tenant_id=session.tenant_id,
                subject_id=session.subject_id,
                operation_id=approved_action.operation,
                contract_version=approved_action.contract_version,
                policy_decision_id=risk.decision_id,
                approval_receipt_id=record.approval_id,
                purpose=approved_action.purpose,
                deadline=self._deadlines[execution_id],
                input=approved_action.normalized_input,
            ),
        )
        finished_at = self._clock()
        state = self._action_state(result.status)
        if state == "unknown_outcome":
            reason = "OUTCOME_UNRESOLVED"
        elif state == "succeeded":
            reason = "RESULT_VALIDATED"
        else:
            reason = "DEFINITE_FAILURE"
        error_code = result.error.code if result.error else None
        retryable = bool(result.error and result.error.retryable)
        result_reference = None
        if result.data is not None and isinstance(result.data.get("event_id"), str):
            result_reference = f"event:{result.data['event_id']}"
        attempt = ExecutionAttempt(
            attempt_id=(
                f"attempt_{execution_id.removeprefix('exec_')}_{action_index + 1:03d}"
                f"_{attempt_number:02d}"
            ),
            number=attempt_number,
            connector_id=result.source_system,
            connector_version="0.1.0",
            started_at=now,
            finished_at=finished_at,
            delivery_status="unknown" if state == "unknown_outcome" else "confirmed_received",
            result_reference=result_reference,
            error_code=error_code,
        )
        updated_action = dispatching.model_copy(
            update={
                "state": state,
                "transitions": (
                    *dispatching.transitions,
                    self._transition("dispatching", state, finished_at, reason),
                ),
                "attempts": (*current.attempts, attempt),
                "result_reference": result_reference,
                "error_code": error_code,
                "retryable": retryable,
            }
        )
        actions = list(record.actions)
        actions[action_index] = updated_action
        aggregate = self._aggregate(tuple(actions))
        updated = record.model_copy(
            update={
                "state": aggregate,
                "recovery_disposition": self._recovery_disposition(aggregate),
                "updated_at": finished_at,
                "actions": tuple(actions),
            }
        )
        self._records[execution_id] = updated
        self._audit(
            f"action.retry_{state}",
            execution_id,
            session,
            f"dispatching_to_{state}",
            {"action_id": action_id, "attempt_number": attempt_number},
        )
        return updated

    def reconcile(
        self,
        execution_id: str,
        session: SessionContext,
        resolver: ReconciliationResolver,
    ) -> ExecutionRecord:
        record = self._records.get(execution_id)
        if record is None:
            raise ExecutionRejected("execution record was not found")
        identity = (record.tenant_id, record.actor_subject_id, record.session_id)
        if identity != (session.tenant_id, session.subject_id, session.session_id):
            raise ExecutionRejected("reconciliation session does not match execution identity")
        if record.state not in {"unknown_outcome", "manual_attention"}:
            return record
        if record.state == "manual_attention":
            return record

        now = self._clock()
        actions = list(record.actions)
        for index, action in enumerate(actions):
            if action.state != "unknown_outcome":
                continue
            reconciling = action.model_copy(
                update={
                    "state": "reconciling",
                    "transitions": (
                        *action.transitions,
                        self._transition(
                            "unknown_outcome", "reconciling", now, "RECONCILIATION_STARTED"
                        ),
                    ),
                }
            )
            self._audit(
                "reconciliation.started",
                execution_id,
                session,
                "unknown_outcome_to_reconciling",
                {"action_id": action.action_id},
            )
            outcome = resolver.resolve(execution_id, reconciling, session)
            finished_at = action.attempts[-1].finished_at
            if outcome.status in {"succeeded", "failed"}:
                resolved_state = outcome.status
                reason = "RECONCILIATION_RESOLVED"
            elif finished_at is not None and now >= finished_at + self.RECONCILIATION_DEADLINE:
                resolved_state = "manual_attention"
                reason = "RECONCILIATION_DEADLINE_EXCEEDED"
            else:
                resolved_state = "unknown_outcome"
                reason = "RECONCILIATION_PENDING"
            actions[index] = reconciling.model_copy(
                update={
                    "state": resolved_state,
                    "transitions": (
                        *reconciling.transitions,
                        self._transition("reconciling", resolved_state, now, reason),
                    ),
                    "result_reference": outcome.result_reference or action.result_reference,
                    "error_code": outcome.error_code if resolved_state == "failed" else None,
                    "reconciliation_provenance": outcome.provenance,
                }
            )
            event_type = "reconciliation.pending"
            if resolved_state == "manual_attention":
                event_type = "manual_attention.required"
            elif resolved_state in {"succeeded", "failed"}:
                event_type = "reconciliation.resolved"
            self._audit(
                event_type,
                execution_id,
                session,
                f"reconciling_to_{resolved_state}",
                {"action_id": action.action_id, "provenance": outcome.provenance},
            )

        aggregate = self._aggregate(tuple(actions))
        updated = record.model_copy(
            update={
                "state": aggregate,
                "recovery_disposition": self._recovery_disposition(aggregate),
                "updated_at": now,
                "actions": tuple(actions),
            }
        )
        self._records[execution_id] = updated
        return updated

    def _preflight(self, plan: ActionPlan) -> None:
        if any(action.operation not in self.SUPPORTED_MUTATIONS for action in plan.actions):
            raise ExecutionRejected("operation is not supported by the approved executor")
        for action in plan.actions:
            if action.contract_version != "1.0":
                raise ExecutionRejected("action uses an unsupported contract version")
            if not isinstance(action.normalized_input.get("idempotency_key"), str):
                raise ExecutionRejected("mutating action requires an idempotency key")
            if action.operation == "calendar.replace_event":
                required = {"event_id", "expected_event_version", "participant_subject_ids"}
                if not required <= set(action.normalized_input):
                    raise ExecutionRejected("replacement action lacks a freshness snapshot")

    @staticmethod
    def _claimed_record(action, at: datetime) -> ActionExecutionResult:
        return ActionExecutionResult(
            action_id=action.action_id,
            operation=action.operation,
            input_hash=canonical_input_hash(action.normalized_input),
            idempotency_key=str(action.normalized_input["idempotency_key"]),
            state="claimed",
            transitions=(
                ApprovedBatchExecutor._transition(
                    "prepared", "claimed", at, "APPROVAL_CLAIMED"
                ),
            ),
        )

    @staticmethod
    def _transition(from_state: str, to_state: str, at: datetime, reason: str) -> StateTransition:
        return StateTransition.model_validate(
            {"from": from_state, "to": to_state, "at": at, "reason": reason}
        )

    def _audit(
        self,
        event_type: str,
        execution_id: str,
        session: SessionContext,
        transition: str,
        metadata: dict[str, object],
    ) -> None:
        if self._audit_sink is None:
            return
        self._audit_sequence += 1
        self._audit_sink.append(
            AuditEvent(
                event_id=f"audit_{execution_id.removeprefix('exec_')}_{self._audit_sequence:04d}",
                event_type=event_type,
                tenant_id=session.tenant_id,
                actor_subject_id=session.subject_id,
                occurred_at=self._clock(),
                correlation_id=execution_id,
                component="execution",
                transition=transition,
                metadata=metadata,
            )
        )

    @staticmethod
    def _action_state(status: str) -> str:
        if status == "succeeded":
            return "succeeded"
        if status == "unknown_outcome":
            return "unknown_outcome"
        return "failed"

    @staticmethod
    def _aggregate(actions: tuple[ActionExecutionResult, ...]) -> str:
        states = {action.state for action in actions}
        if "manual_attention" in states:
            return "manual_attention"
        if "unknown_outcome" in states or states & {"prepared", "claimed", "dispatching"}:
            return "unknown_outcome"
        succeeded = sum(action.state == "succeeded" for action in actions)
        if succeeded == len(actions):
            return "completed"
        if succeeded:
            return "partially_completed"
        return "failed"

    @staticmethod
    def _recovery_disposition(state: str) -> str:
        if state == "unknown_outcome":
            return "reconciliation_required"
        if state == "manual_attention":
            return "manual_attention_required"
        if state == "partially_completed":
            return "separate_compensation_plan_required"
        return "none"
