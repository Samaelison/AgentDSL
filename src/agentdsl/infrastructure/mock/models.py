"""Internal records for the local synthetic source systems."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MockRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Department(MockRecord):
    department_id: str
    display_name: str
    status: Literal["active", "inactive"] = "active"


class Employee(MockRecord):
    tenant_id: str
    subject_id: str
    display_name: str
    primary_email: str
    job_title: str
    department_id: str
    manager_subject_id: str | None
    status: Literal["active", "suspended", "disabled"] = "active"
    time_zone: str = "Europe/Berlin"


class LeaveBalance(MockRecord):
    subject_id: str
    available: float = Field(ge=0, multiple_of=0.25)
    reserved: float = Field(ge=0, multiple_of=0.25)
    period_start: date
    period_end: date


class NonWorkingDay(MockRecord):
    day: date
    kind: Literal[
        "weekend",
        "public_holiday",
        "regional_holiday",
        "corporate_holiday",
        "personal_schedule",
    ]
    name: str
    jurisdiction: str | None = None


class CalendarEvent(MockRecord):
    event_id: str
    owner_subject_id: str
    participant_subject_ids: tuple[str, ...]
    title: str
    starts_at: datetime
    ends_at: datetime
    availability: Literal["free", "tentative", "busy", "out_of_office"] = "busy"
    importance: Literal["low", "normal", "high", "critical", "unspecified"] = "normal"
    mobility: Literal["movable", "non_movable", "unspecified"] = "movable"
    categories: tuple[str, ...] = ()
    version: str = "v1"


class AvailabilitySlot(MockRecord):
    starts_at: datetime
    ends_at: datetime
    participant_subject_ids: tuple[str, ...]


class CreatedEvent(MockRecord):
    event_id: str
    replayed: bool
    participant_subject_ids: tuple[str, ...]


class ReplacedEvent(MockRecord):
    event_id: str
    event_version: str
    replayed: bool
    removed_subject_ids: tuple[str, ...]
    added_subject_ids: tuple[str, ...]
    participant_subject_ids: tuple[str, ...]
