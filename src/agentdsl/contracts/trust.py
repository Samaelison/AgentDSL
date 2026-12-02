"""Distinct types for security-relevant trust boundaries."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=128)]


class BoundaryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UserMessage(BoundaryModel):
    text: Annotated[str, Field(min_length=1, max_length=32_000)]


class SessionContext(BoundaryModel):
    tenant_id: Identifier
    subject_id: Identifier
    session_id: Identifier
    authenticated_at: datetime
    expires_at: datetime
    assurance: Identifier

    @model_validator(mode="after")
    def validate_lifetime(self) -> "SessionContext":
        if self.authenticated_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("session timestamps must include a time zone")
        if self.expires_at <= self.authenticated_at:
            raise ValueError("session must expire after authentication")
        return self


class UntrustedModelResult(BoundaryModel):
    provider: Identifier
    model_id: Identifier
    content: str
    received_at: datetime


class ProposedOperation(BoundaryModel):
    step_id: Identifier
    operation_id: Identifier
    depends_on: tuple[Identifier, ...] = ()


class PlanProposal(BoundaryModel):
    normalized_goal: Annotated[str, Field(min_length=1, max_length=4_000)]
    intents: tuple[Identifier, ...]
    requested_operations: tuple[ProposedOperation, ...]
    missing_fields: tuple[Identifier, ...] = ()


class TrustedCompilationContext(BoundaryModel):
    tenant_id: Identifier
    subject_id: Identifier
    session_id: Identifier
    task_id: Identifier
    registry_snapshot_id: Identifier
    policy_snapshot_id: Identifier


class IRStep(BoundaryModel):
    step_id: Identifier
    kind: Literal[
        "operation",
        "deterministic",
        "bounded_map",
        "user_choice",
        "action_plan",
        "approval_gate",
        "aggregate",
    ]
    depends_on: tuple[Identifier, ...] = ()


class ExecutionIR(BoundaryModel):
    ir_id: Identifier
    revision: Annotated[int, Field(ge=1)]
    parent_ir_id: Identifier | None = None
    task_id: Identifier
    tenant_id: Identifier
    subject_id: Identifier
    steps: tuple[IRStep, ...]
    content_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class AuthorizedInvocation(BoundaryModel):
    invocation_id: Identifier
    execution_id: Identifier
    tenant_id: Identifier
    subject_id: Identifier
    operation_id: Identifier
    contract_version: Identifier
    policy_decision_id: Identifier
    approval_receipt_id: Identifier | None = None
    purpose: Identifier
    deadline: datetime
    input: dict[str, JsonValue]

    @model_validator(mode="after")
    def validate_deadline(self) -> "AuthorizedInvocation":
        if self.deadline.tzinfo is None:
            raise ValueError("invocation deadline must include a time zone")
        return self


class OperationError(BoundaryModel):
    code: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{2,127}$")]
    category: Literal[
        "validation",
        "authentication",
        "authorization",
        "not_found",
        "conflict",
        "transient",
        "permanent",
        "unknown_outcome",
    ]
    safe_message: Annotated[str, Field(min_length=1, max_length=500)]
    retryable: bool = False
    retry_after_ms: Annotated[int, Field(ge=0, le=86_400_000)] | None = None


class ConnectorResult(BoundaryModel):
    invocation_id: Identifier
    status: Identifier
    raw_data: dict[str, JsonValue] | None = None
    error: OperationError | None = None
    source_system: Identifier
    observed_at: datetime

    @model_validator(mode="after")
    def validate_payload(self) -> "ConnectorResult":
        if (self.raw_data is None) == (self.error is None):
            raise ValueError("connector result must contain exactly one of raw_data or error")
        return self


class ValidatedOperationResult(BoundaryModel):
    invocation_id: Identifier
    status: Identifier
    data: dict[str, JsonValue] | None = None
    error: OperationError | None = None
    source_system: Identifier
    observed_at: datetime

    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_payload(self) -> "ValidatedOperationResult":
        if (self.data is None) == (self.error is None):
            raise ValueError("operation result must contain exactly one of data or error")
        return self
