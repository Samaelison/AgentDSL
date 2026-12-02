"""Reproducible synthetic company used by local adapters and tests."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .models import CalendarEvent, Department, Employee, LeaveBalance, NonWorkingDay

BERLIN = ZoneInfo("Europe/Berlin")
DEMO_TENANT_ID = "tenant_demo"
DEMO_ACTOR_SUBJECT_ID = "sub_anna_001"


@dataclass
class SyntheticOrganization:
    tenant_id: str
    revision: str
    departments: dict[str, Department]
    employees: dict[str, Employee]
    leave_balances: dict[str, LeaveBalance]
    holidays: dict[date, NonWorkingDay]
    events_by_subject: dict[str, list[CalendarEvent]]
    idempotency_records: dict[str, tuple[tuple[object, ...], str]] = field(default_factory=dict)
    events_by_id: dict[str, CalendarEvent] = field(default_factory=dict)


def _subject_id(index: int) -> str:
    return DEMO_ACTOR_SUBJECT_ID if index == 1 else f"sub_employee_{index:03d}"


def build_synthetic_organization(employee_count: int = 60) -> SyntheticOrganization:
    """Build the same tenant on every run without random or external data."""
    if not 50 <= employee_count <= 100:
        raise ValueError("Synthetic organization must contain between 50 and 100 employees")

    department_count = 6
    departments = {
        f"dep_{letter}": Department(
            department_id=f"dep_{letter}",
            display_name=f"Отдел {letter.upper()}",
        )
        for letter in "abcdef"
    }
    department_ids = tuple(departments)
    department_size = employee_count // department_count
    disabled_indices = {10, 30, 50}
    employees: dict[str, Employee] = {}
    department_heads: dict[str, str] = {}

    for index in range(1, employee_count + 1):
        department_index = min((index - 1) // department_size, department_count - 1)
        department_id = department_ids[department_index]
        subject_id = _subject_id(index)
        is_head = department_id not in department_heads
        if is_head:
            department_heads[department_id] = subject_id
        display_name = "Анна Иванова" if index == 1 else f"Сотрудник {index:03d}"
        email_local = "anna.ivanova" if index == 1 else f"employee{index:03d}"
        employees[subject_id] = Employee(
            tenant_id=DEMO_TENANT_ID,
            subject_id=subject_id,
            display_name=display_name,
            primary_email=f"{email_local}@example.test",
            job_title="Руководитель отдела" if is_head else "Специалист",
            department_id=department_id,
            manager_subject_id=None if is_head else department_heads[department_id],
            status="disabled" if index in disabled_indices else "active",
        )

    leave_balances = {
        employee.subject_id: LeaveBalance(
            subject_id=employee.subject_id,
            available=float(12 + (index % 9)),
            reserved=float(index % 3),
            period_start=date(2027, 1, 1),
            period_end=date(2027, 12, 31),
        )
        for index, employee in enumerate(employees.values(), start=1)
    }

    holidays = {
        date(2027, 1, 1): NonWorkingDay(
            day=date(2027, 1, 1),
            kind="public_holiday",
            name="Новый год",
            jurisdiction="DE-BE",
        ),
        date(2027, 8, 6): NonWorkingDay(
            day=date(2027, 8, 6),
            kind="corporate_holiday",
            name="Корпоративный выходной (synthetic)",
        ),
        date(2027, 10, 3): NonWorkingDay(
            day=date(2027, 10, 3),
            kind="public_holiday",
            name="День германского единства",
            jurisdiction="DE",
        ),
        date(2027, 12, 25): NonWorkingDay(
            day=date(2027, 12, 25),
            kind="public_holiday",
            name="Рождество",
            jurisdiction="DE",
        ),
        date(2027, 12, 26): NonWorkingDay(
            day=date(2027, 12, 26),
            kind="public_holiday",
            name="Второй день Рождества",
            jurisdiction="DE",
        ),
    }

    events_by_subject: defaultdict[str, list[CalendarEvent]] = defaultdict(list)
    events_by_id: dict[str, CalendarEvent] = {}
    protected = CalendarEvent(
        event_id="evt_quarter_review",
        owner_subject_id=DEMO_ACTOR_SUBJECT_ID,
        participant_subject_ids=(DEMO_ACTOR_SUBJECT_ID,),
        title="Quarterly review",
        starts_at=datetime(2027, 8, 16, 9, 0, tzinfo=BERLIN),
        ends_at=datetime(2027, 8, 16, 12, 0, tzinfo=BERLIN),
        importance="high",
        mobility="non_movable",
        categories=("leadership_review",),
    )
    events_by_subject[DEMO_ACTOR_SUBJECT_ID].append(protected)
    events_by_id[protected.event_id] = protected

    active_employees = [employee for employee in employees.values() if employee.status == "active"]
    for index, employee in enumerate(active_employees, start=1):
        starts_at = datetime(2027, 9, 1, 9 + (index % 4), 0, tzinfo=BERLIN)
        event = CalendarEvent(
            event_id=f"evt_seed_{index:03d}",
            owner_subject_id=employee.subject_id,
            participant_subject_ids=(employee.subject_id,),
            title="Existing commitment",
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=1),
            categories=("existing_commitment",),
        )
        events_by_subject[employee.subject_id].append(event)
        events_by_id[event.event_id] = event

    return SyntheticOrganization(
        tenant_id=DEMO_TENANT_ID,
        revision="synthetic-org-v1",
        departments=departments,
        employees=employees,
        leave_balances=leave_balances,
        holidays=holidays,
        events_by_subject=dict(events_by_subject),
        events_by_id=events_by_id,
    )
