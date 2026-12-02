from typing import Protocol

from agentdsl.contracts import (
    AuthorizedInvocation,
    ConnectorResult,
    SessionContext,
    ValidatedOperationResult,
)


class ToolGateway(Protocol):
    def invoke(
        self, session: SessionContext, invocation: AuthorizedInvocation
    ) -> ValidatedOperationResult: ...


class ConnectorHost(Protocol):
    def dispatch(
        self, session: SessionContext, invocation: AuthorizedInvocation
    ) -> ConnectorResult: ...
