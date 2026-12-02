from __future__ import annotations

import sys
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.contracts import SessionContext
from agentdsl.infrastructure.mock import (
    MockCalendarAdapter,
    MockDirectoryAdapter,
    MockLeaveAdapter,
    MockWorkCalendarAdapter,
    build_synthetic_organization,
)
from agentdsl.leave_planning import (
    DeterministicLeaveOptimizer,
    LeaveOptimizationInput,
    ProtectedDateRange,
)
from agentdsl.scheduling import (
    AvailabilityWindow,
    DeterministicOneToOneScheduler,
    SchedulingRequest,
)

BERLIN = ZoneInfo("Europe/Berlin")


class DeterministicVerticalSliceTests(unittest.TestCase):
    def test_leave_then_department_one_to_ones_without_llm(self) -> None:
        organization = build_synthetic_organization()
        authenticated_at = datetime(2026, 8, 19, 8, 0, tzinfo=timezone.utc)
        session = SessionContext(
            tenant_id="tenant_demo",
            subject_id="sub_anna_001",
            session_id="ses_vertical_001",
            authenticated_at=authenticated_at,
            expires_at=authenticated_at + timedelta(hours=8),
            assurance="aal1-like",
        )
        directory = MockDirectoryAdapter(organization)
        leave = MockLeaveAdapter(organization)
        work_calendar = MockWorkCalendarAdapter(organization)
        calendar = MockCalendarAdapter(organization)

        balance = leave.get_own_balance(session, date(2027, 8, 1))
        non_working = work_calendar.list_non_working_days(
            session, date(2027, 8, 1), date(2027, 8, 31)
        )
        protected = calendar.list_own_events(
            session,
            datetime(2027, 8, 1, 0, 0, tzinfo=BERLIN),
            datetime(2027, 9, 1, 0, 0, tzinfo=BERLIN),
        )
        leave_options = DeterministicLeaveOptimizer().optimize(
            LeaveOptimizationInput(
                period_start=date(2027, 8, 1),
                period_end=date(2027, 8, 31),
                available_leave_days=int(balance.available),
                non_working_days=tuple(item.day for item in non_working),
                requested_leave_days=10,
                protected_ranges=tuple(
                    ProtectedDateRange(
                        event_id=event.event_id,
                        starts_on=event.starts_at.date(),
                        ends_on=event.ends_at.date(),
                    )
                    for event in protected
                    if event.importance in {"high", "critical"} or event.mobility == "non_movable"
                ),
                max_options=10,
            )
        )
        self.assertTrue(leave_options)
        selected_leave = leave_options[0]
        self.assertEqual(10, selected_leave.charged_leave_days)
        self.assertEqual((), selected_leave.protected_event_conflicts)

        department = directory.resolve_department(session, "Отдел A")
        self.assertEqual(1, len(department))
        members = directory.list_department_members(session, department[0].department_id)
        participants = tuple(
            member.subject_id for member in members if member.subject_id != session.subject_id
        )
        self.assertEqual(8, len(participants))

        meeting_window_start = datetime(2027, 9, 1, 9, 0, tzinfo=BERLIN)
        meeting_window_end = datetime(2027, 9, 15, 17, 0, tzinfo=BERLIN)
        availability: list[AvailabilityWindow] = []
        for participant in participants:
            slots = calendar.find_availability(
                session,
                (participant,),
                meeting_window_start,
                meeting_window_end,
                45,
                max_results=500,
            )
            availability.extend(
                AvailabilityWindow(
                    subject_id=participant,
                    starts_at=slot.starts_at,
                    ends_at=slot.ends_at,
                )
                for slot in slots
            )

        schedule = DeterministicOneToOneScheduler().schedule(
            SchedulingRequest(
                participants=participants,
                windows=tuple(availability),
                duration_preference_minutes=(45, 30),
                max_meetings_per_day=2,
            )
        )
        self.assertEqual(8, len(schedule.scheduled))
        self.assertEqual((), schedule.unscheduled_subject_ids)
        daily_counts = Counter(item.starts_at.date() for item in schedule.scheduled)
        self.assertTrue(all(count <= 2 for count in daily_counts.values()))

        created_event_ids: list[str] = []
        for sequence, meeting in enumerate(schedule.scheduled, start=1):
            created = calendar.create_event(
                session,
                (meeting.subject_id,),
                "One-to-one",
                meeting.starts_at,
                meeting.ends_at,
                f"idem_vertical_{sequence:04d}",
            )
            self.assertFalse(created.replayed)
            created_event_ids.append(created.event_id)

        self.assertEqual(8, len(set(created_event_ids)))
        first_meeting = schedule.scheduled[0]
        replay = calendar.create_event(
            session,
            (first_meeting.subject_id,),
            "One-to-one",
            first_meeting.starts_at,
            first_meeting.ends_at,
            "idem_vertical_0001",
        )
        self.assertTrue(replay.replayed)
        self.assertEqual(created_event_ids[0], replay.event_id)


if __name__ == "__main__":
    unittest.main()
