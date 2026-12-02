"""Versioned boundary types shared through explicit module interfaces."""

from .trust import (
    AuthorizedInvocation,
    ConnectorResult,
    ExecutionIR,
    OperationError,
    PlanProposal,
    SessionContext,
    TrustedCompilationContext,
    UntrustedModelResult,
    UserMessage,
    ValidatedOperationResult,
)

__all__ = [
    "AuthorizedInvocation",
    "ConnectorResult",
    "ExecutionIR",
    "OperationError",
    "PlanProposal",
    "SessionContext",
    "TrustedCompilationContext",
    "UntrustedModelResult",
    "UserMessage",
    "ValidatedOperationResult",
]
