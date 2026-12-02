"""Canonical connector host mapping for the synthetic organization."""

from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentdsl.contracts import (
    AuthorizedInvocation,
    ConnectorResult,
    OperationError,
    SessionContext,
)

from .adapters import (
    MockCalendarAdapter,
    MockConnectorError,
    MockDirectoryAdapter,
    MockLeaveAdapter,
    MockWorkCalendarAdapter,
)
from .organization import SyntheticOrganization


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Period(_Input):
    starts_on: date
    ends_on: date


class _Window(_Input):
    starts_at: datetime
    ends_at: datetime


class _ResolveDepartmentInput(_Input):
    query: Annotated[str, Field(min_length=1, max_length=200)]
    locale: str | None = None
    max_results: Annotated[int, Field(ge=1, le=20)] = 10


class _ListDepartmentMembersInput(_Input):
    department_id: str
    include_inactive: bool = False
    page_size: Annotated[int, Field(ge=1, le=200)] = 100
    cursor: str | None = None


class _GetOwnBalanceInput(_Input):
    as_of_date: date | None = None


class _ListNonWorkingDaysInput(_Input):
    period: _Period
    include_weekends: bool = True


class _CountWorkingDaysInput(_Input):
    period: _Period


class _ListOwnEventsInput(_Input):
    window: _Window
    include_titles: bool = False
    max_results: Annotated[int, Field(ge=1, le=500)] = 100


class _FindAvailabilityInput(_Input):
    participant_subject_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=100)]
    window: _Window
    duration_minutes: Annotated[int, Field(ge=15, le=480, multiple_of=5)]
    time_zone: str
    working_hours_only: bool = True
    max_results: Annotated[int, Field(ge=1, le=50)] = 10


class _CreateEventInput(_Input):
    participant_subject_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=100)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    idempotency_key: Annotated[str, Field(pattern=r"^idem_[A-Za-z0-9][A-Za-z0-9_-]{7,127}$")]


class _ReplaceEventInput(_Input):
    event_id: str
    expected_event_version: str
    participant_subject_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=100)]
    idempotency_key: Annotated[str, Field(pattern=r"^idem_[A-Za-z0-9][A-Za-z0-9_-]{7,127}$")]
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class MockConnectorHost:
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

    def __init__(
        self,
        organization: SyntheticOrganization,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._directory = MockDirectoryAdapter(organization)
        self._leave = MockLeaveAdapter(organization)
        self._work_calendar = MockWorkCalendarAdapter(organization)
        self._calendar = MockCalendarAdapter(organization)

    def dispatch(
        self, session: SessionContext, invocation: AuthorizedInvocation
    ) -> ConnectorResult:
        source = self.SOURCE_BY_OPERATION.get(invocation.operation_id, "mock-unknown")
        try:
            data = self._dispatch_validated(session, invocation)
            return ConnectorResult(
                invocation_id=invocation.invocation_id,
                status="succeeded",
                raw_data=data,
                source_system=source,
                observed_at=self._clock(),
            )
        except ValidationError:
            return self._failure(
                invocation,
                source,
                OperationError(
                    code="INVALID_OPERATION_INPUT",
                    category="validation",
                    safe_message="Параметры корпоративной операции не прошли проверку.",
                ),
            )
        except MockConnectorError as error:
            return self._failure(invocation, source, self._map_error(error))

    def _dispatch_validated(
        self, session: SessionContext, invocation: AuthorizedInvocation
    ) -> dict[str, object]:
        operation = invocation.operation_id
        if operation == "directory.resolve_department":
            value = _ResolveDepartmentInput.model_validate(invocation.input)
            matches = self._directory.resolve_department(session, value.query)[: value.max_results]
            resolution = "not_found" if not matches else "unique" if len(matches) == 1 else "ambiguous"
            return {"resolution": resolution, "matches": self._dump_many(matches), "source": self._source("mock-directory")}
        if operation == "directory.list_department_members":
            value = _ListDepartmentMembersInput.model_validate(invocation.input)
            members = self._directory.list_department_members(
                session, value.department_id, include_inactive=value.include_inactive
            )[: value.page_size]
            return {
                "department_id": value.department_id,
                "members": [
                    {
                        "subject_id": member.subject_id,
                        "display_name": member.display_name,
                        "primary_email": member.primary_email,
                        "job_title": member.job_title,
                        "department_id": member.department_id,
                        "status": member.status,
                    }
                    for member in members
                ],
                "source": self._source("mock-directory"),
            }
        if operation == "leave.get_own_balance":
            value = _GetOwnBalanceInput.model_validate(invocation.input)
            balance = self._leave.get_own_balance(session, value.as_of_date)
            return {
                "available": balance.available,
                "reserved": balance.reserved,
                "unit": "working_days",
                "period": {
                    "starts_on": balance.period_start.isoformat(),
                    "ends_on": balance.period_end.isoformat(),
                },
                "source": self._source("mock-hr-leave"),
            }
        if operation == "work_calendar.list_non_working_days":
            value = _ListNonWorkingDaysInput.model_validate(invocation.input)
            days = self._work_calendar.list_non_working_days(
                session, value.period.starts_on, value.period.ends_on,
                include_weekends=value.include_weekends,
            )
            return {
                "calendar_id": "workcal_tenant_demo",
                "calendar_revision": "synthetic-1",
                "time_zone": "Europe/Berlin",
                "period": value.period.model_dump(mode="json"),
                "weekend_days": ["saturday", "sunday"],
                "days": [
                    {"date": item.day.isoformat(), "kind": item.kind, "name": item.name, **({"jurisdiction": item.jurisdiction} if item.jurisdiction else {})}
                    for item in days
                ],
                "source": self._source("mock-work-calendar"),
            }
        if operation == "work_calendar.count_working_days":
            value = _CountWorkingDaysInput.model_validate(invocation.input)
            days = self._work_calendar.list_non_working_days(
                session, value.period.starts_on, value.period.ends_on
            )
            total = (value.period.ends_on - value.period.starts_on).days + 1
            breakdown = {kind: 0 for kind in ("weekend", "public_holiday", "regional_holiday", "corporate_holiday", "personal_schedule")}
            for item in days:
                breakdown[item.kind] += 1
            return {
                "calendar_id": "workcal_tenant_demo",
                "calendar_revision": "synthetic-1",
                "period": value.period.model_dump(mode="json"),
                "working_days": total - len(days),
                "non_working_days": len(days),
                "total_calendar_days": total,
                "breakdown": breakdown,
                "source": self._source("mock-work-calendar"),
            }
        if operation == "calendar.list_own_events":
            value = _ListOwnEventsInput.model_validate(invocation.input)
            events = self._calendar.list_own_events(
                session, value.window.starts_at, value.window.ends_at,
                include_titles=value.include_titles,
            )[: value.max_results]
            return {"events": self._dump_many(events, exclude={"owner_subject_id", "participant_subject_ids"}), "time_zone": "Europe/Berlin", "source": self._source("mock-calendar")}
        if operation == "calendar.find_availability":
            value = _FindAvailabilityInput.model_validate(invocation.input)
            slots = self._calendar.find_availability(
                session, value.participant_subject_ids, value.window.starts_at,
                value.window.ends_at, value.duration_minutes, max_results=value.max_results,
            )
            return {"slots": self._dump_many(slots), "time_zone": value.time_zone, "source": self._source("mock-calendar")}
        if operation == "calendar.create_event":
            value = _CreateEventInput.model_validate(invocation.input)
            created = self._calendar.create_event(
                session, value.participant_subject_ids, value.title, value.starts_at,
                value.ends_at, value.idempotency_key,
            )
            return {
                "event_id": created.event_id,
                "status": "created",
                "participants": [
                    {"subject_id": subject_id, "status": "invited"}
                    for subject_id in created.participant_subject_ids
                ],
                "source": self._source("mock-calendar"),
            }
        if operation == "calendar.replace_event":
            value = _ReplaceEventInput.model_validate(invocation.input)
            replaced = self._calendar.replace_event(
                session,
                value.event_id,
                value.expected_event_version,
                value.participant_subject_ids,
                value.idempotency_key,
                title=value.title,
            )
            return {
                "event_id": replaced.event_id,
                "event_version": replaced.event_version,
                "status": "replaced",
                "removed_participants": [
                    {"subject_id": subject_id, "notification": "cancellation_requested"}
                    for subject_id in replaced.removed_subject_ids
                ],
                "added_participants": [
                    {"subject_id": subject_id, "status": "invited"}
                    for subject_id in replaced.added_subject_ids
                ],
                "source": self._source("mock-calendar"),
            }
        raise MockConnectorError("OPERATION_NOT_SUPPORTED", "Операция не поддерживается.")

    def _source(self, system: str) -> dict[str, object]:
        return {"source": system, "observed_at": self._clock().isoformat()}

    @staticmethod
    def _dump_many(items: tuple[BaseModel, ...], *, exclude: set[str] | None = None) -> list[dict[str, object]]:
        return [item.model_dump(mode="json", exclude=exclude or set()) for item in items]

    def _failure(
        self, invocation: AuthorizedInvocation, source: str, error: OperationError
    ) -> ConnectorResult:
        status = "temporarily_unavailable" if error.category == "transient" else "failed"
        return ConnectorResult(
            invocation_id=invocation.invocation_id,
            status=status,
            error=error,
            source_system=source,
            observed_at=self._clock(),
        )

    @staticmethod
    def _map_error(error: MockConnectorError) -> OperationError:
        if "TENANT" in error.code or "ACCESS" in error.code or "IDENTITY_DISABLED" in error.code:
            category = "authorization"
        elif "NOT_FOUND" in error.code:
            category = "not_found"
        elif "CONFLICT" in error.code:
            category = "conflict"
        elif error.code.startswith("INVALID") or "REQUIRED" in error.code or error.code == "VALIDATION_ERROR":
            category = "validation"
        else:
            category = "permanent"
        return OperationError(
            code=error.code,
            category=category,
            safe_message=error.safe_message,
        )
