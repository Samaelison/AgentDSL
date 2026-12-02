from datetime import datetime, timedelta
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from agentdsl.approvals import ApprovalReceipt
from agentdsl.audit import AuditEvent
from agentdsl.contracts import SessionContext


class ClaimedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    item_id: str
    task_id: str
    lease_token: str
    leased_until: datetime


class StateTransition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    from_state: str = Field(alias="from", serialization_alias="from")
    to_state: str = Field(alias="to", serialization_alias="to")
    at: datetime
    reason: str


class ExecutionAttempt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    attempt_id: str
    number: int
    connector_id: str
    connector_version: str
    started_at: datetime
    finished_at: datetime | None = None
    delivery_status: Literal[
        "not_dispatched", "dispatched", "confirmed_received", "unknown"
    ]
    result_reference: str | None = None
    error_code: str | None = None


class ActionExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action_id: str
    operation: str
    input_hash: str
    idempotency_key: str
    state: Literal[
        "prepared",
        "claimed",
        "dispatching",
        "succeeded",
        "failed",
        "unknown_outcome",
        "reconciling",
        "manual_attention",
    ]
    transitions: tuple[StateTransition, ...] = ()
    attempts: tuple[ExecutionAttempt, ...] = ()
    result_reference: str | None = None
    error_code: str | None = None
    retryable: bool = False
    reconciliation_provenance: str | None = None


class ReconciliationOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["succeeded", "failed", "unresolved"]
    observed_at: datetime
    provenance: str = Field(min_length=1, max_length=500)
    result_reference: str | None = None
    error_code: str | None = None


class ReconciliationResolver(Protocol):
    def resolve(
        self,
        execution_id: str,
        action: ActionExecutionResult,
        session: SessionContext,
    ) -> ReconciliationOutcome: ...


class ExecutionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    execution_id: str
    plan_id: str
    plan_hash: str
    approval_id: str
    tenant_id: str
    actor_subject_id: str
    session_id: str
    state: Literal[
        "completed", "partially_completed", "failed", "unknown_outcome", "manual_attention"
    ]
    recovery_disposition: Literal[
        "none",
        "separate_compensation_plan_required",
        "reconciliation_required",
        "manual_attention_required",
    ] = "none"
    created_at: datetime
    updated_at: datetime
    actions: tuple[ActionExecutionResult, ...]


class TaskQueue(Protocol):
    def enqueue(self, task_id: str, available_at: datetime, kind: str) -> str: ...

    def claim(self, worker_id: str, lease_duration: timedelta) -> ClaimedItem | None: ...

    def renew(self, item_id: str, lease_token: str, duration: timedelta) -> bool: ...

    def complete(self, item_id: str, lease_token: str) -> None: ...


class ExecutionApplication(Protocol):
    def enqueue(self, ir_id: str) -> str: ...

    def advance(self, execution_id: str, lease_token: str) -> str: ...


class ExecutionPersistence(Protocol):
    def reserve_claimed_execution(
        self,
        receipt: ApprovalReceipt,
        record: ExecutionRecord,
        audit_events: tuple[AuditEvent, ...],
    ) -> None: ...
