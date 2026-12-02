"""Immutable action-plan, risk and approval boundary types."""

from datetime import datetime
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from agentdsl.contracts import SessionContext


class ApprovalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ActionPlanAction(ApprovalModel):
    action_id: str
    operation: str
    contract_version: str
    purpose: str
    normalized_input: dict[str, JsonValue]
    target_snapshot: dict[str, JsonValue]


class ActionPlan(ApprovalModel):
    plan_id: str
    tenant_id: str
    actor_subject_id: str
    session_id: str
    chat_id: str
    task_id: str
    capability_id: str
    capability_version: str
    actions: Annotated[tuple[ActionPlanAction, ...], Field(min_length=1, max_length=10)]
    created_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def validate_plan(self) -> "ActionPlan":
        if self.created_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("plan timestamps must include a time zone")
        if self.expires_at <= self.created_at:
            raise ValueError("plan must expire after creation")
        if len({action.action_id for action in self.actions}) != len(self.actions):
            raise ValueError("action ids must be unique")
        shapes = {
            (action.operation, action.contract_version, action.purpose)
            for action in self.actions
        }
        if len(shapes) != 1:
            raise ValueError("an approved batch must contain homogeneous actions")
        return self


class RiskDecision(ApprovalModel):
    decision_id: str
    plan_id: str
    tenant_id: str
    actor_subject_id: str
    baseline: Literal["R0", "R1", "R2", "R3", "R4"]
    risk_level: Literal["R0", "R1", "R2", "R3", "R4"]
    approval_level: Literal["A0", "A1", "A2", "A3", "A4"]
    modifiers: tuple[str, ...] = ()
    policy_profile: str
    decision: Literal[
        "allow",
        "require_approval",
        "require_step_up",
        "require_second_party",
        "deny",
        "manual_handoff",
    ]
    evaluated_at: datetime

    @model_validator(mode="after")
    def prevent_risk_downgrade(self) -> "RiskDecision":
        if int(self.risk_level[1]) < int(self.baseline[1]):
            raise ValueError("effective risk cannot be below baseline")
        return self


class ApprovalReceipt(ApprovalModel):
    approval_id: str
    challenge_id: str
    plan_id: str
    plan_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    tenant_id: str
    approved_by: str
    session_id: str
    approved_at: datetime
    expires_at: datetime
    method: Literal["explicit_confirmation", "step_up", "second_party"]
    single_use: Literal[True] = True

    @model_validator(mode="after")
    def validate_lifetime(self) -> "ApprovalReceipt":
        if self.approved_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("approval timestamps must include a time zone")
        if self.expires_at <= self.approved_at:
            raise ValueError("approval must expire after it is granted")
        return self


class ApprovalApplication(Protocol):
    def claim(
        self,
        receipt_id: str,
        plan: ActionPlan,
        risk: RiskDecision,
        session: SessionContext,
        execution_id: str,
    ) -> ApprovalReceipt: ...
