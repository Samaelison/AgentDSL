"""Trusted validation boundary in front of connector hosts."""

from collections.abc import Callable
from datetime import datetime, timezone
import json

from agentdsl.contracts import (
    AuthorizedInvocation,
    SessionContext,
    ValidatedOperationResult,
)

from .public import ConnectorHost


class ToolGatewayRejected(RuntimeError):
    """Raised before dispatch when a trusted platform invariant is violated."""


class CanonicalToolGateway:
    ALLOWED_STATUSES = {
        "succeeded",
        "failed",
        "partially_succeeded",
        "unknown_outcome",
        "rejected_by_source",
        "temporarily_unavailable",
    }
    MUTATING_OPERATIONS = {"calendar.create_event", "calendar.replace_event"}
    SUPPORTED_OPERATIONS = {
        "directory.resolve_department",
        "directory.list_department_members",
        "leave.get_own_balance",
        "work_calendar.list_non_working_days",
        "work_calendar.count_working_days",
        "calendar.list_own_events",
        "calendar.find_availability",
        "calendar.create_event",
        "calendar.replace_event",
    }
    SOURCE_BY_OPERATION = {
        "directory.resolve_department": "mock-directory",
        "directory.list_department_members": "mock-directory",
        "leave.get_own_balance": "mock-hr-leave",
        "work_calendar.list_non_working_days": "mock-work-calendar",
        "work_calendar.count_working_days": "mock-work-calendar",
        "calendar.list_own_events": "mock-calendar",
        "calendar.find_availability": "mock-calendar",
        "calendar.create_event": "mock-calendar",
        "calendar.replace_event": "mock-calendar",
    }
    OUTPUT_FIELDS = {
        "directory.resolve_department": ({"resolution", "matches", "source"}, set()),
        "directory.list_department_members": (
            {"department_id", "members", "source"},
            {"next_cursor"},
        ),
        "leave.get_own_balance": (
            {"available", "reserved", "unit", "period", "source"},
            {"expires_on"},
        ),
        "work_calendar.list_non_working_days": (
            {"calendar_id", "calendar_revision", "time_zone", "period", "weekend_days", "days", "source"},
            set(),
        ),
        "work_calendar.count_working_days": (
            {"calendar_id", "calendar_revision", "period", "working_days", "non_working_days", "total_calendar_days", "breakdown", "source"},
            set(),
        ),
        "calendar.list_own_events": ({"events", "time_zone", "source"}, set()),
        "calendar.find_availability": ({"slots", "time_zone", "source"}, set()),
        "calendar.create_event": ({"event_id", "status", "participants", "source"}, set()),
        "calendar.replace_event": (
            {"event_id", "event_version", "status", "removed_participants", "added_participants", "source"},
            set(),
        ),
    }
    MAX_RESULT_BYTES = 1_000_000

    def __init__(
        self,
        host: ConnectorHost,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._host = host
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def invoke(
        self, session: SessionContext, invocation: AuthorizedInvocation
    ) -> ValidatedOperationResult:
        now = self._clock()
        self._validate_trusted_context(session, invocation, now)
        result = self._host.dispatch(session, invocation)
        if result.invocation_id != invocation.invocation_id:
            raise ToolGatewayRejected("connector returned a mismatched invocation id")
        if result.status not in self.ALLOWED_STATUSES:
            raise ToolGatewayRejected("connector returned an unsupported status")
        if result.source_system != self.SOURCE_BY_OPERATION[invocation.operation_id]:
            raise ToolGatewayRejected("connector returned an unexpected source system")
        if result.observed_at.tzinfo is None:
            raise ToolGatewayRejected("connector observation time must include a time zone")
        if result.status == "succeeded":
            if result.raw_data is None:
                raise ToolGatewayRejected("successful connector result has no data")
            self._validate_output(invocation.operation_id, result.raw_data)
        elif result.error is None:
            raise ToolGatewayRejected("unsuccessful connector result has no safe error")
        return ValidatedOperationResult(
            invocation_id=result.invocation_id,
            status=result.status,
            data=result.raw_data,
            error=result.error,
            source_system=result.source_system,
            observed_at=result.observed_at,
        )

    def _validate_trusted_context(
        self,
        session: SessionContext,
        invocation: AuthorizedInvocation,
        now: datetime,
    ) -> None:
        if now.tzinfo is None:
            raise ToolGatewayRejected("gateway clock must include a time zone")
        if session.expires_at <= now:
            raise ToolGatewayRejected("authentication session has expired")
        if invocation.deadline <= now:
            raise ToolGatewayRejected("invocation deadline has expired")
        if (invocation.tenant_id, invocation.subject_id) != (
            session.tenant_id,
            session.subject_id,
        ):
            raise ToolGatewayRejected("invocation identity does not match trusted session")
        if invocation.operation_id not in self.SUPPORTED_OPERATIONS:
            raise ToolGatewayRejected("operation is not registered")
        if invocation.contract_version != "1.0":
            raise ToolGatewayRejected("contract version is not supported")
        if (
            invocation.operation_id in self.MUTATING_OPERATIONS
            and invocation.approval_receipt_id is None
        ):
            raise ToolGatewayRejected("mutating operation requires an approval receipt")

    def _validate_output(self, operation_id: str, data: dict[str, object]) -> None:
        required, optional = self.OUTPUT_FIELDS[operation_id]
        actual = set(data)
        if not required <= actual or not actual <= required | optional:
            raise ToolGatewayRejected("connector output does not match the operation contract")
        try:
            encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise ToolGatewayRejected("connector output is not canonical JSON") from error
        if len(encoded.encode("utf-8")) > self.MAX_RESULT_BYTES:
            raise ToolGatewayRejected("connector output exceeds the size limit")
