from typing import Protocol

from pydantic import BaseModel, ConfigDict

from agentdsl.contracts import SessionContext, UserMessage


class TaskAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task_id: str
    chat_id: str


class ConversationApplication(Protocol):
    def submit_message(
        self, chat_id: str, session: SessionContext, message: UserMessage
    ) -> TaskAccepted: ...

    def archive_chat(self, chat_id: str, session: SessionContext, reason: str) -> None: ...
