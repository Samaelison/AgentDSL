from typing import Protocol

from agentdsl.contracts import SessionContext


class IdentityApplication(Protocol):
    def require_session(self, session_token: str) -> SessionContext: ...

    def revoke_session(self, session_id: str, reason: str) -> None: ...
