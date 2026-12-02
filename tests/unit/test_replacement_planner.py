from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.scheduling import (  # noqa: E402
    AvailabilityWindow,
    DeterministicReplacementPlanner,
    PolicyVerifiedReplaceableEvent,
    ReplacementPlanningRequest,
)

BERLIN = ZoneInfo("Europe/Berlin")


class ReplacementPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.planner = DeterministicReplacementPlanner()
        self.organizer = "sub_anna_001"
        self.first_start = datetime(2027, 9, 6, 9, 0, tzinfo=BERLIN)

    def event(self, index: int) -> PolicyVerifiedReplaceableEvent:
        starts_at = self.first_start + timedelta(hours=index)
        return PolicyVerifiedReplaceableEvent(
            event_id=f"evt_replace_{index}",
            event_version="v1",
            owner_subject_id=self.organizer,
            removed_subject_ids=(f"sub_old_{index}",),
            starts_at=starts_at,
            ends_at=starts_at + timedelta(minutes=45),
            policy_decision_id=f"policy_decision_{index}",
        )

    def test_plans_exact_atomic_replacements_without_mutating_source(self) -> None:
        events = (self.event(0), self.event(1))
        participants = ("sub_new_1", "sub_new_2")
        request = ReplacementPlanningRequest(
            organizer_subject_id=self.organizer,
            replacement_subject_ids=participants,
            replaceable_events=events,
            participant_availability=tuple(
                AvailabilityWindow(
                    subject_id=subject_id,
                    starts_at=self.first_start,
                    ends_at=self.first_start + timedelta(hours=3),
                )
                for subject_id in participants
            ),
        )

        result = self.planner.plan(request)

        self.assertEqual(("evt_replace_0", "evt_replace_1"), result.virtual_excluded_event_ids)
        self.assertEqual((), result.unresolved_subject_ids)
        self.assertEqual(participants, tuple(item.added_subject_id for item in result.replacements))
        self.assertEqual(
            tuple((event.starts_at, event.ends_at) for event in events),
            tuple((item.starts_at, item.ends_at) for item in result.replacements),
        )
        self.assertEqual("v1", events[0].event_version)

    def test_returns_unresolved_participant_and_excludes_only_used_event(self) -> None:
        available = "sub_new_available"
        unavailable = "sub_new_unavailable"
        result = self.planner.plan(
            ReplacementPlanningRequest(
                organizer_subject_id=self.organizer,
                replacement_subject_ids=(available, unavailable),
                replaceable_events=(self.event(0), self.event(1)),
                participant_availability=(
                    AvailabilityWindow(
                        subject_id=available,
                        starts_at=self.first_start,
                        ends_at=self.first_start + timedelta(minutes=45),
                    ),
                ),
            )
        )

        self.assertEqual(("evt_replace_0",), result.virtual_excluded_event_ids)
        self.assertEqual((unavailable,), result.unresolved_subject_ids)

    def test_rejects_event_not_owned_by_organizer(self) -> None:
        event = self.event(0).model_copy(update={"owner_subject_id": "sub_someone_else"})
        with self.assertRaises(ValidationError):
            ReplacementPlanningRequest(
                organizer_subject_id=self.organizer,
                replacement_subject_ids=("sub_new_1",),
                replaceable_events=(event,),
                participant_availability=(),
            )

    def test_requires_trusted_policy_decision_reference(self) -> None:
        with self.assertRaises(ValidationError):
            PolicyVerifiedReplaceableEvent.model_validate(
                self.event(0).model_dump() | {"policy_decision_id": ""}
            )

    def test_result_is_deterministic(self) -> None:
        request = ReplacementPlanningRequest(
            organizer_subject_id=self.organizer,
            replacement_subject_ids=("sub_new_1",),
            replaceable_events=(self.event(0),),
            participant_availability=(
                AvailabilityWindow(
                    subject_id="sub_new_1",
                    starts_at=self.first_start,
                    ends_at=self.first_start + timedelta(hours=1),
                ),
            ),
        )
        self.assertEqual(self.planner.plan(request), self.planner.plan(request))


if __name__ == "__main__":
    unittest.main()
