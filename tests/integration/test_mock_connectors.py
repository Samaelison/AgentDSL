from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.contracts import SessionContext
from agentdsl.infrastructure.mock import (
    MockCalendarAdapter,
    MockConnectorError,
    MockDirectoryAdapter,
    MockLeaveAdapter,
    MockWorkCalendarAdapter,
    build_synthetic_organization,
)

BERLIN = ZoneInfo("Europe/Berlin")


def session(tenant_id: str = "tenant_demo", subject_id: str = "sub_anna_001") -> SessionContext:
    authenticated_at = datetime(2026, 8, 19, 8, 0, tzinfo=timezone.utc)
    return SessionContext(
        tenant_id=tenant_id,
        subject_id=subject_id,
        session_id="ses_test_001",
        authenticated_at=authenticated_at,
        expires_at=authenticated_at + timedelta(hours=8),
        assurance="aal1-like",
    )


class SyntheticOrganizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.organization = build_synthetic_organization()
        self.directory = MockDirectoryAdapter(self.organization)
        self.leave = MockLeaveAdapter(self.organization)
        self.work_calendar = MockWorkCalendarAdapter(self.organization)
        self.calendar = MockCalendarAdapter(self.organization)
        self.session = session()

    def test_fixture_has_expected_scale_and_unique_identity(self) -> None:
        self.assertEqual(60, len(self.organization.employees))
        self.assertEqual(6, len(self.organization.departments))
        emails = {employee.primary_email for employee in self.organization.employees.values()}
        self.assertEqual(60, len(emails))

    def test_employee_count_is_bounded(self) -> None:
        with self.assertRaises(ValueError):
            build_synthetic_organization(49)
        with self.assertRaises(ValueError):
            build_synthetic_organization(101)

    def test_tenant_isolation_is_fail_closed(self) -> None:
        with self.assertRaises(MockConnectorError) as raised:
            self.leave.get_own_balance(session(tenant_id="tenant_other"))
        self.assertEqual("TENANT_ACCESS_DENIED", raised.exception.code)

    def test_leave_balance_is_bound_to_session_actor(self) -> None:
        balance = self.leave.get_own_balance(self.session, date(2027, 8, 1))
        self.assertEqual(self.session.subject_id, balance.subject_id)
        self.assertGreaterEqual(balance.available, 0)

    def test_directory_resolves_and_filters_disabled_member(self) -> None:
        matches = self.directory.resolve_department(self.session, "Отдел A")
        self.assertEqual(("dep_a",), tuple(match.department_id for match in matches))
        active = self.directory.list_department_members(self.session, "dep_a")
        all_members = self.directory.list_department_members(
            self.session, "dep_a", include_inactive=True
        )
        self.assertEqual(9, len(active))
        self.assertEqual(10, len(all_members))
        self.assertNotIn("disabled", {employee.status for employee in active})

    def test_work_calendar_counts_weekends_and_synthetic_holiday(self) -> None:
        days = self.work_calendar.list_non_working_days(
            self.session, date(2027, 8, 2), date(2027, 8, 8)
        )
        self.assertEqual(
            {date(2027, 8, 6), date(2027, 8, 7), date(2027, 8, 8)},
            {item.day for item in days},
        )
        self.assertEqual(
            4,
            self.work_calendar.count_working_days(
                self.session, date(2027, 8, 2), date(2027, 8, 8)
            ),
        )

    def test_own_calendar_hides_title_by_default(self) -> None:
        events = self.calendar.list_own_events(
            self.session,
            datetime(2027, 8, 16, 0, 0, tzinfo=BERLIN),
            datetime(2027, 8, 17, 0, 0, tzinfo=BERLIN),
        )
        self.assertEqual("Скрыто", events[0].title)

    def test_availability_avoids_existing_events(self) -> None:
        participant = "sub_employee_002"
        slots = self.calendar.find_availability(
            self.session,
            (participant,),
            datetime(2027, 9, 1, 9, 0, tzinfo=BERLIN),
            datetime(2027, 9, 1, 17, 0, tzinfo=BERLIN),
            45,
            max_results=5,
        )
        self.assertTrue(slots)
        for slot in slots:
            self.assertFalse(
                any(
                    event.starts_at < slot.ends_at and slot.starts_at < event.ends_at
                    for subject_id in slot.participant_subject_ids
                    for event in self.organization.events_by_subject.get(subject_id, [])
                )
            )

    def test_calendar_create_is_idempotent(self) -> None:
        participant = "sub_employee_002"
        starts_at = datetime(2027, 9, 2, 15, 0, tzinfo=BERLIN)
        first = self.calendar.create_event(
            self.session,
            (participant,),
            "One-to-one",
            starts_at,
            starts_at + timedelta(minutes=45),
            "idem_calendar_0001",
        )
        replay = self.calendar.create_event(
            self.session,
            (participant,),
            "One-to-one",
            starts_at,
            starts_at + timedelta(minutes=45),
            "idem_calendar_0001",
        )
        self.assertFalse(first.replayed)
        self.assertTrue(replay.replayed)
        self.assertEqual(first.event_id, replay.event_id)

    def test_idempotency_key_cannot_be_reused_for_changed_action(self) -> None:
        participant = "sub_employee_002"
        starts_at = datetime(2027, 9, 2, 15, 0, tzinfo=BERLIN)
        self.calendar.create_event(
            self.session,
            (participant,),
            "One-to-one",
            starts_at,
            starts_at + timedelta(minutes=45),
            "idem_calendar_0002",
        )
        with self.assertRaises(MockConnectorError) as raised:
            self.calendar.create_event(
                self.session,
                (participant,),
                "Changed title",
                starts_at,
                starts_at + timedelta(minutes=45),
                "idem_calendar_0002",
            )
        self.assertEqual("IDEMPOTENCY_CONFLICT", raised.exception.code)

    def test_disabled_participant_is_rejected(self) -> None:
        starts_at = datetime(2027, 9, 2, 15, 0, tzinfo=BERLIN)
        with self.assertRaises(MockConnectorError) as raised:
            self.calendar.create_event(
                self.session,
                ("sub_employee_010",),
                "One-to-one",
                starts_at,
                starts_at + timedelta(minutes=45),
                "idem_calendar_0003",
            )
        self.assertEqual("IDENTITY_DISABLED", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
