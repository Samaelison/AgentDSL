"""Local adapters implementing canonical behavior over synthetic records."""

from datetime import date, datetime, time, timedelta
from hashlib import sha256
from typing import Iterable
from zoneinfo import ZoneInfo

from agentdsl.contracts import SessionContext

from .models import (
    AvailabilitySlot,
    CalendarEvent,
    CreatedEvent,
    Department,
    Employee,
    LeaveBalance,
    NonWorkingDay,
    ReplacedEvent,
)
from .organization import SyntheticOrganization


class MockConnectorError(RuntimeError):
    def __init__(self, code: str, safe_message: str) -> None:
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class _TenantBoundAdapter:
    def __init__(self, organization: SyntheticOrganization) -> None:
        self.organization = organization

    def _require_actor(self, session: SessionContext) -> Employee:
        if session.tenant_id != self.organization.tenant_id:
            raise MockConnectorError("TENANT_ACCESS_DENIED", "Организация недоступна.")
        employee = self.organization.employees.get(session.subject_id)
        if employee is None or employee.status != "active":
            raise MockConnectorError("IDENTITY_DISABLED", "Учётная запись недоступна.")
        return employee


class MockDirectoryAdapter(_TenantBoundAdapter):
    def resolve_department(self, session: SessionContext, query: str) -> tuple[Department, ...]:
        self._require_actor(session)
        normalized = query.strip().casefold()
        if not normalized:
            raise MockConnectorError("VALIDATION_ERROR", "Название отдела не задано.")
        exact = tuple(
            department
            for department in self.organization.departments.values()
            if normalized in {department.department_id.casefold(), department.display_name.casefold()}
        )
        if exact:
            return exact
        return tuple(
            department
            for department in self.organization.departments.values()
            if normalized in department.display_name.casefold()
        )

    def list_department_members(
        self,
        session: SessionContext,
        department_id: str,
        *,
        include_inactive: bool = False,
    ) -> tuple[Employee, ...]:
        self._require_actor(session)
        if department_id not in self.organization.departments:
            raise MockConnectorError("DEPARTMENT_NOT_FOUND", "Отдел не найден.")
        return tuple(
            sorted(
                (
                    employee
                    for employee in self.organization.employees.values()
                    if employee.department_id == department_id
                    and (include_inactive or employee.status == "active")
                ),
                key=lambda employee: employee.subject_id,
            )
        )


class MockLeaveAdapter(_TenantBoundAdapter):
    def get_own_balance(self, session: SessionContext, as_of_date: date | None = None) -> LeaveBalance:
        actor = self._require_actor(session)
        balance = self.organization.leave_balances[actor.subject_id]
        effective_date = as_of_date or balance.period_start
        if not balance.period_start <= effective_date <= balance.period_end:
            raise MockConnectorError("LEAVE_PERIOD_NOT_FOUND", "Для этой даты нет отпускного периода.")
        return balance


class MockWorkCalendarAdapter(_TenantBoundAdapter):
    WEEKEND_DAYS = {5, 6}

    def list_non_working_days(
        self,
        session: SessionContext,
        starts_on: date,
        ends_on: date,
        *,
        include_weekends: bool = True,
    ) -> tuple[NonWorkingDay, ...]:
        self._require_actor(session)
        if ends_on < starts_on:
            raise MockConnectorError("INVALID_PERIOD", "Конец периода раньше начала.")
        days: list[NonWorkingDay] = []
        current = starts_on
        while current <= ends_on:
            holiday = self.organization.holidays.get(current)
            if holiday is not None:
                days.append(holiday)
            elif include_weekends and current.weekday() in self.WEEKEND_DAYS:
                days.append(NonWorkingDay(day=current, kind="weekend", name="Выходной"))
            current += timedelta(days=1)
        return tuple(days)

    def count_working_days(
        self, session: SessionContext, starts_on: date, ends_on: date
    ) -> int:
        non_working = {
            item.day
            for item in self.list_non_working_days(session, starts_on, ends_on)
        }
        total = (ends_on - starts_on).days + 1
        return total - len(non_working)


class MockCalendarAdapter(_TenantBoundAdapter):
    def list_own_events(
        self,
        session: SessionContext,
        starts_at: datetime,
        ends_at: datetime,
        *,
        include_titles: bool = False,
    ) -> tuple[CalendarEvent, ...]:
        actor = self._require_actor(session)
        self._validate_window(starts_at, ends_at)
        events = (
            event
            for event in self.organization.events_by_subject.get(actor.subject_id, [])
            if event.starts_at < ends_at and starts_at < event.ends_at
        )
        if include_titles:
            return tuple(sorted(events, key=lambda event: event.starts_at))
        return tuple(
            event.model_copy(update={"title": "Скрыто"})
            for event in sorted(events, key=lambda event: event.starts_at)
        )

    def find_availability(
        self,
        session: SessionContext,
        participant_subject_ids: tuple[str, ...],
        starts_at: datetime,
        ends_at: datetime,
        duration_minutes: int,
        *,
        max_results: int = 10,
    ) -> tuple[AvailabilitySlot, ...]:
        actor = self._require_actor(session)
        self._validate_window(starts_at, ends_at)
        if not 15 <= duration_minutes <= 480 or duration_minutes % 5:
            raise MockConnectorError("INVALID_DURATION", "Недопустимая длительность встречи.")
        subjects = tuple(dict.fromkeys((actor.subject_id, *participant_subject_ids)))
        self._require_active_subjects(subjects)
        duration = timedelta(minutes=duration_minutes)
        slots: list[AvailabilitySlot] = []
        cursor = starts_at
        while cursor + duration <= ends_at and len(slots) < max_results:
            if self._within_working_hours(cursor, cursor + duration) and not self._is_busy(
                subjects, cursor, cursor + duration
            ):
                slots.append(
                    AvailabilitySlot(
                        starts_at=cursor,
                        ends_at=cursor + duration,
                        participant_subject_ids=subjects,
                    )
                )
            cursor += timedelta(minutes=15)
        return tuple(slots)

    def create_event(
        self,
        session: SessionContext,
        participant_subject_ids: tuple[str, ...],
        title: str,
        starts_at: datetime,
        ends_at: datetime,
        idempotency_key: str,
    ) -> CreatedEvent:
        actor = self._require_actor(session)
        self._validate_window(starts_at, ends_at)
        if not idempotency_key.startswith("idem_") or len(idempotency_key) < 13:
            raise MockConnectorError("INVALID_IDEMPOTENCY_KEY", "Некорректный idempotency key.")
        subjects = tuple(dict.fromkeys((actor.subject_id, *participant_subject_ids)))
        self._require_active_subjects(subjects)
        fingerprint: tuple[object, ...] = (subjects, title, starts_at, ends_at)
        existing = self.organization.idempotency_records.get(idempotency_key)
        if existing is not None:
            previous_fingerprint, event_id = existing
            if previous_fingerprint != fingerprint:
                raise MockConnectorError(
                    "IDEMPOTENCY_CONFLICT",
                    "Этот idempotency key уже использован для другого действия.",
                )
            event = self.organization.events_by_id[event_id]
            return CreatedEvent(
                event_id=event.event_id,
                replayed=True,
                participant_subject_ids=event.participant_subject_ids,
            )
        if self._is_busy(subjects, starts_at, ends_at):
            raise MockConnectorError("CALENDAR_CONFLICT", "Интервал уже занят.")

        digest = sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
        event = CalendarEvent(
            event_id=f"evt_mock_{digest}",
            owner_subject_id=actor.subject_id,
            participant_subject_ids=subjects,
            title=title,
            starts_at=starts_at,
            ends_at=ends_at,
            categories=("agentdsl_created",),
        )
        self.organization.events_by_id[event.event_id] = event
        for subject_id in subjects:
            self.organization.events_by_subject.setdefault(subject_id, []).append(event)
        self.organization.idempotency_records[idempotency_key] = (fingerprint, event.event_id)
        return CreatedEvent(
            event_id=event.event_id,
            replayed=False,
            participant_subject_ids=subjects,
        )

    def replace_event(
        self,
        session: SessionContext,
        event_id: str,
        expected_event_version: str,
        participant_subject_ids: tuple[str, ...],
        idempotency_key: str,
        *,
        title: str | None = None,
    ) -> ReplacedEvent:
        actor = self._require_actor(session)
        if not idempotency_key.startswith("idem_") or len(idempotency_key) < 13:
            raise MockConnectorError("INVALID_IDEMPOTENCY_KEY", "Некорректный idempotency key.")
        existing_event = self.organization.events_by_id.get(event_id)
        if existing_event is None or existing_event.owner_subject_id != actor.subject_id:
            raise MockConnectorError("EVENT_NOT_FOUND", "Событие не найдено.")
        new_subjects = tuple(dict.fromkeys((actor.subject_id, *participant_subject_ids)))
        self._require_active_subjects(new_subjects)
        fingerprint: tuple[object, ...] = (
            "replace_event",
            event_id,
            expected_event_version,
            new_subjects,
            title,
        )
        replay = self.organization.idempotency_records.get(idempotency_key)
        if replay is not None:
            previous_fingerprint, previous_event_id = replay
            if previous_fingerprint != fingerprint:
                raise MockConnectorError(
                    "IDEMPOTENCY_CONFLICT",
                    "Этот idempotency key уже использован для другого действия.",
                )
            current = self.organization.events_by_id[previous_event_id]
            return self._replacement_result(existing_event, current, replayed=True)
        if existing_event.version != expected_event_version:
            raise MockConnectorError(
                "EVENT_VERSION_CONFLICT",
                "Событие изменилось после подготовки плана.",
            )
        next_version = f"v{int(existing_event.version.removeprefix('v')) + 1}"
        updated = existing_event.model_copy(
            update={
                "participant_subject_ids": new_subjects,
                "title": title or existing_event.title,
                "version": next_version,
            }
        )
        for subject_id in existing_event.participant_subject_ids:
            self.organization.events_by_subject[subject_id] = [
                item
                for item in self.organization.events_by_subject.get(subject_id, [])
                if item.event_id != event_id
            ]
        for subject_id in new_subjects:
            self.organization.events_by_subject.setdefault(subject_id, []).append(updated)
        self.organization.events_by_id[event_id] = updated
        self.organization.idempotency_records[idempotency_key] = (fingerprint, event_id)
        return self._replacement_result(existing_event, updated, replayed=False)

    @staticmethod
    def _replacement_result(
        previous: CalendarEvent, current: CalendarEvent, *, replayed: bool
    ) -> ReplacedEvent:
        previous_subjects = set(previous.participant_subject_ids)
        current_subjects = set(current.participant_subject_ids)
        return ReplacedEvent(
            event_id=current.event_id,
            event_version=current.version,
            replayed=replayed,
            removed_subject_ids=tuple(sorted(previous_subjects - current_subjects)),
            added_subject_ids=tuple(sorted(current_subjects - previous_subjects)),
            participant_subject_ids=current.participant_subject_ids,
        )

    def _require_active_subjects(self, subject_ids: Iterable[str]) -> None:
        for subject_id in subject_ids:
            employee = self.organization.employees.get(subject_id)
            if employee is None:
                raise MockConnectorError("IDENTITY_NOT_FOUND", "Участник не найден.")
            if employee.status != "active":
                raise MockConnectorError("IDENTITY_DISABLED", "Участник недоступен.")

    @staticmethod
    def _validate_window(starts_at: datetime, ends_at: datetime) -> None:
        if starts_at.tzinfo is None or ends_at.tzinfo is None:
            raise MockConnectorError("TIME_ZONE_REQUIRED", "Требуется часовой пояс.")
        if ends_at <= starts_at:
            raise MockConnectorError("INVALID_TIME_WINDOW", "Некорректный интервал.")

    def _within_working_hours(self, starts_at: datetime, ends_at: datetime) -> bool:
        local_zone = ZoneInfo("Europe/Berlin")
        local_start = starts_at.astimezone(local_zone)
        local_end = ends_at.astimezone(local_zone)
        if local_start.date() != local_end.date() or local_start.weekday() >= 5:
            return False
        if local_start.date() in self.organization.holidays:
            return False
        return local_start.time() >= time(9, 0) and local_end.time() <= time(17, 0)

    def _is_busy(
        self, subject_ids: Iterable[str], starts_at: datetime, ends_at: datetime
    ) -> bool:
        return any(
            event.availability != "free"
            and event.starts_at < ends_at
            and starts_at < event.ends_at
            for subject_id in subject_ids
            for event in self.organization.events_by_subject.get(subject_id, [])
        )
