from __future__ import annotations

import sys
import unittest
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.scheduling import (
    AvailabilityWindow,
    DeterministicOneToOneScheduler,
    SchedulingRequest,
)

BERLIN = ZoneInfo("Europe/Berlin")


class OneToOneSchedulerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scheduler = DeterministicOneToOneScheduler()

    def test_schedules_complete_department_without_overlap(self) -> None:
        participants = tuple(f"sub_employee_{index:03d}" for index in range(2, 10))
        available_days = (1, 2, 3, 6)
        windows = tuple(
            AvailabilityWindow(
                subject_id=subject_id,
                starts_at=datetime(2027, 9, day, 9, 0, tzinfo=BERLIN),
                ends_at=datetime(2027, 9, day, 17, 0, tzinfo=BERLIN),
            )
            for subject_id in participants
            for day in available_days
        )
        result = self.scheduler.schedule(
            SchedulingRequest(
                participants=participants,
                windows=windows,
                duration_preference_minutes=(45, 30),
                max_meetings_per_day=2,
            )
        )
        self.assertEqual(8, len(result.scheduled))
        self.assertEqual((), result.unscheduled_subject_ids)
        self.assertEqual({45}, {meeting.duration_minutes for meeting in result.scheduled})
        daily = Counter(meeting.starts_at.date() for meeting in result.scheduled)
        self.assertTrue(all(count <= 2 for count in daily.values()))
        for index, meeting in enumerate(result.scheduled):
            for other in result.scheduled[index + 1 :]:
                self.assertFalse(
                    meeting.starts_at < other.ends_at and other.starts_at < meeting.ends_at
                )

    def test_falls_back_from_45_to_30_minutes(self) -> None:
        participant = "sub_employee_002"
        starts_at = datetime(2027, 9, 1, 9, 0, tzinfo=BERLIN)
        result = self.scheduler.schedule(
            SchedulingRequest(
                participants=(participant,),
                windows=(
                    AvailabilityWindow(
                        subject_id=participant,
                        starts_at=starts_at,
                        ends_at=starts_at + timedelta(minutes=30),
                    ),
                ),
                duration_preference_minutes=(45, 30),
                max_meetings_per_day=2,
            )
        )
        self.assertEqual(30, result.scheduled[0].duration_minutes)

    def test_unscheduled_participant_is_explicit(self) -> None:
        result = self.scheduler.schedule(
            SchedulingRequest(
                participants=("sub_employee_002",),
                windows=(),
                duration_preference_minutes=(45, 30),
                max_meetings_per_day=2,
            )
        )
        self.assertEqual((), result.scheduled)
        self.assertEqual(("sub_employee_002",), result.unscheduled_subject_ids)

    def test_duplicate_participant_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            SchedulingRequest(
                participants=("sub_employee_002", "sub_employee_002"),
                windows=(),
                max_meetings_per_day=2,
            )

    def test_result_is_deterministic(self) -> None:
        participant = "sub_employee_002"
        request = SchedulingRequest(
            participants=(participant,),
            windows=(
                AvailabilityWindow(
                    subject_id=participant,
                    starts_at=datetime(2027, 9, 1, 9, 0, tzinfo=BERLIN),
                    ends_at=datetime(2027, 9, 1, 12, 0, tzinfo=BERLIN),
                ),
            ),
            max_meetings_per_day=2,
        )
        self.assertEqual(self.scheduler.schedule(request), self.scheduler.schedule(request))


if __name__ == "__main__":
    unittest.main()
