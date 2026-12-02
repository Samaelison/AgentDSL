"""Deterministic one-to-one scheduling with explicit fallback and omissions."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta

from .public import (
    AvailabilityWindow,
    PlannedReplacement,
    ReplacementPlanningRequest,
    ReplacementPlanningResult,
    ScheduledMeeting,
    SchedulingRequest,
    SchedulingResult,
)


class DeterministicOneToOneScheduler:
    def schedule(self, request: SchedulingRequest) -> SchedulingResult:
        windows_by_subject = defaultdict(list)
        for window in request.windows:
            windows_by_subject[window.subject_id].append(window)
        for windows in windows_by_subject.values():
            windows.sort(key=lambda window: (window.starts_at, window.ends_at))

        scheduled: list[ScheduledMeeting] = []
        daily_counts: Counter[object] = Counter()
        unscheduled: list[str] = []

        for subject_id in request.participants:
            selected: ScheduledMeeting | None = None
            for duration_minutes in request.duration_preference_minutes:
                duration = timedelta(minutes=duration_minutes)
                for window in windows_by_subject.get(subject_id, []):
                    candidate_start = _ceil_to_quarter_hour(window.starts_at)
                    while candidate_start + duration <= window.ends_at:
                        candidate_end = candidate_start + duration
                        daily_limit_available = (
                            daily_counts[candidate_start.date()] < request.max_meetings_per_day
                        )
                        if daily_limit_available and not _overlaps(
                            scheduled, candidate_start, candidate_end
                        ):
                            selected = ScheduledMeeting(
                                subject_id=subject_id,
                                starts_at=candidate_start,
                                ends_at=candidate_end,
                                duration_minutes=duration_minutes,
                            )
                            break
                        candidate_start += timedelta(minutes=15)
                    if selected is not None:
                        break
                if selected is not None:
                    break

            if selected is None:
                unscheduled.append(subject_id)
                continue
            scheduled.append(selected)
            daily_counts[selected.starts_at.date()] += 1

        return SchedulingResult(
            scheduled=tuple(scheduled),
            unscheduled_subject_ids=tuple(unscheduled),
        )


class DeterministicReplacementPlanner:
    """Map policy-verified source events to available replacement participants."""

    def plan(self, request: ReplacementPlanningRequest) -> ReplacementPlanningResult:
        availability_by_subject = defaultdict(list)
        for window in request.participant_availability:
            availability_by_subject[window.subject_id].append(window)
        for windows in availability_by_subject.values():
            windows.sort(key=lambda window: (window.starts_at, window.ends_at))

        unused_events = sorted(
            request.replaceable_events,
            key=lambda event: (event.starts_at, event.ends_at, event.event_id),
        )
        replacements: list[PlannedReplacement] = []
        unresolved: list[str] = []

        for subject_id in request.replacement_subject_ids:
            selected_index = next(
                (
                    index
                    for index, event in enumerate(unused_events)
                    if _is_available_for_event(
                        availability_by_subject.get(subject_id, ()),
                        event.starts_at,
                        event.ends_at,
                    )
                ),
                None,
            )
            if selected_index is None:
                unresolved.append(subject_id)
                continue
            event = unused_events.pop(selected_index)
            replacements.append(
                PlannedReplacement(
                    event_id=event.event_id,
                    expected_event_version=event.event_version,
                    removed_subject_ids=event.removed_subject_ids,
                    added_subject_id=subject_id,
                    starts_at=event.starts_at,
                    ends_at=event.ends_at,
                    policy_decision_id=event.policy_decision_id,
                )
            )

        return ReplacementPlanningResult(
            replacements=tuple(replacements),
            virtual_excluded_event_ids=tuple(
                replacement.event_id for replacement in replacements
            ),
            unresolved_subject_ids=tuple(unresolved),
        )


def _overlaps(
    scheduled: list[ScheduledMeeting], starts_at: datetime, ends_at: datetime
) -> bool:
    return any(
        meeting.starts_at < ends_at and starts_at < meeting.ends_at
        for meeting in scheduled
    )


def _ceil_to_quarter_hour(value: datetime) -> datetime:
    rounded = value.replace(second=0, microsecond=0)
    remainder = rounded.minute % 15
    if remainder:
        rounded += timedelta(minutes=15 - remainder)
    return rounded


def _is_available_for_event(
    windows: Iterable[AvailabilityWindow], starts_at: datetime, ends_at: datetime
) -> bool:
    return any(
        window.starts_at <= starts_at and ends_at <= window.ends_at
        for window in windows
    )
