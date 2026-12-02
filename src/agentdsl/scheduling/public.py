from datetime import datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AvailabilityWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    subject_id: str
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def validate_window(self) -> "AvailabilityWindow":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Availability window requires timezone-aware datetimes")
        if self.ends_at <= self.starts_at:
            raise ValueError("Availability window ends before it starts")
        if self.starts_at.date() != self.ends_at.date():
            raise ValueError("Availability window must stay within one local day")
        return self


class SchedulingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    participants: tuple[str, ...]
    windows: tuple[AvailabilityWindow, ...]
    duration_preference_minutes: tuple[int, ...] = (45, 30)
    max_meetings_per_day: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def validate_request(self) -> "SchedulingRequest":
        if not self.participants:
            raise ValueError("At least one participant is required")
        if len(set(self.participants)) != len(self.participants):
            raise ValueError("Participants must be unique")
        if not self.duration_preference_minutes:
            raise ValueError("At least one duration preference is required")
        if any(
            duration < 30 or duration > 45 or duration % 5
            for duration in self.duration_preference_minutes
        ):
            raise ValueError("Durations must be 30-45 minutes in five-minute increments")
        unknown = {window.subject_id for window in self.windows} - set(self.participants)
        if unknown:
            raise ValueError("Availability contains subjects outside the participant set")
        return self


class ScheduledMeeting(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    subject_id: str
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int = Field(ge=30, le=45)


class SchedulingResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scheduled: tuple[ScheduledMeeting, ...]
    unscheduled_subject_ids: tuple[str, ...]


class OneToOneScheduler(Protocol):
    def schedule(self, request: SchedulingRequest) -> SchedulingResult: ...


class PolicyVerifiedReplaceableEvent(BaseModel):
    """Trusted policy output; raw model-provided event ids are not accepted here."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str
    event_version: str
    owner_subject_id: str
    removed_subject_ids: tuple[str, ...]
    starts_at: datetime
    ends_at: datetime
    policy_decision_id: str

    @model_validator(mode="after")
    def validate_event(self) -> "PolicyVerifiedReplaceableEvent":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Replaceable event requires timezone-aware datetimes")
        if self.ends_at <= self.starts_at:
            raise ValueError("Replaceable event ends before it starts")
        if not self.policy_decision_id.strip():
            raise ValueError("Trusted policy decision reference is required")
        if not self.removed_subject_ids:
            raise ValueError("Replacement must remove at least one subject")
        if self.owner_subject_id in self.removed_subject_ids:
            raise ValueError("Organizer cannot be removed from the event")
        if len(set(self.removed_subject_ids)) != len(self.removed_subject_ids):
            raise ValueError("Removed subjects must be unique")
        return self


class ReplacementPlanningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    organizer_subject_id: str
    replacement_subject_ids: tuple[str, ...]
    replaceable_events: tuple[PolicyVerifiedReplaceableEvent, ...]
    participant_availability: tuple[AvailabilityWindow, ...]

    @model_validator(mode="after")
    def validate_request(self) -> "ReplacementPlanningRequest":
        if not self.replacement_subject_ids:
            raise ValueError("At least one replacement subject is required")
        if len(set(self.replacement_subject_ids)) != len(self.replacement_subject_ids):
            raise ValueError("Replacement subjects must be unique")
        if self.organizer_subject_id in self.replacement_subject_ids:
            raise ValueError("Organizer cannot be a replacement subject")
        event_ids = [event.event_id for event in self.replaceable_events]
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("Replaceable event ids must be unique")
        if any(
            event.owner_subject_id != self.organizer_subject_id
            for event in self.replaceable_events
        ):
            raise ValueError("Every replaceable event must belong to the organizer")
        unknown = {
            window.subject_id for window in self.participant_availability
        } - set(self.replacement_subject_ids)
        if unknown:
            raise ValueError("Availability contains subjects outside the replacement set")
        return self


class PlannedReplacement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str
    expected_event_version: str
    removed_subject_ids: tuple[str, ...]
    added_subject_id: str
    starts_at: datetime
    ends_at: datetime
    policy_decision_id: str


class ReplacementPlanningResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    replacements: tuple[PlannedReplacement, ...]
    virtual_excluded_event_ids: tuple[str, ...]
    unresolved_subject_ids: tuple[str, ...]


class ReplacementPlanner(Protocol):
    def plan(self, request: ReplacementPlanningRequest) -> ReplacementPlanningResult: ...
