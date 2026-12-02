from typing import Protocol

from agentdsl.contracts import PlanProposal, SessionContext, UserMessage
from agentdsl.registry import CatalogView


class PlanningApplication(Protocol):
    def propose(
        self,
        task_id: str,
        session: SessionContext,
        message: UserMessage,
        catalog: CatalogView,
    ) -> PlanProposal: ...
