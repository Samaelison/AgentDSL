from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from agentdsl.contracts import SessionContext


class PolicyOutcome(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    STEP_UP = "step_up"
    MANUAL_HANDOFF = "manual_handoff"


class PolicyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    decision_id: str
    outcome: PolicyOutcome
    policy_snapshot_id: str
    reason_code: str


class PolicyApplication(Protocol):
    def authorize(
        self,
        operation_id: str,
        session: SessionContext,
        resource_reference: str | None,
    ) -> PolicyDecision: ...
