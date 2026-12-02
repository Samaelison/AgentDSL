from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.connectors import CanonicalToolGateway, ToolGatewayRejected
from agentdsl.contracts import AuthorizedInvocation, ConnectorResult, SessionContext
from agentdsl.infrastructure.mock import MockConnectorHost, build_synthetic_organization


NOW = datetime(2026, 8, 19, 8, 0, tzinfo=timezone.utc)


class CanonicalToolGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.organization = build_synthetic_organization()
        self.host = MockConnectorHost(self.organization, clock=lambda: NOW)
        self.gateway = CanonicalToolGateway(self.host, clock=lambda: NOW)
        self.session = SessionContext(
            tenant_id="tenant_demo",
            subject_id="sub_anna_001",
            session_id="ses_gateway_001",
            authenticated_at=NOW - timedelta(minutes=5),
            expires_at=NOW + timedelta(hours=2),
            assurance="aal1-like",
        )

    def invocation(
        self,
        operation_id: str,
        input_data: dict[str, object],
        *,
        subject_id: str = "sub_anna_001",
        approval_receipt_id: str | None = None,
        invocation_id: str = "inv_gateway_001",
    ) -> AuthorizedInvocation:
        return AuthorizedInvocation(
            invocation_id=invocation_id,
            execution_id="exec_gateway_001",
            tenant_id="tenant_demo",
            subject_id=subject_id,
            operation_id=operation_id,
            contract_version="1.0",
            policy_decision_id="pol_gateway_001",
            approval_receipt_id=approval_receipt_id,
            purpose="vertical_slice",
            deadline=NOW + timedelta(seconds=10),
            input=input_data,
        )

    def test_read_operation_is_mapped_to_canonical_result(self) -> None:
        result = self.gateway.invoke(
            self.session,
            self.invocation("leave.get_own_balance", {"as_of_date": "2027-08-01"}),
        )
        self.assertEqual("succeeded", result.status)
        self.assertEqual("mock-hr-leave", result.source_system)
        self.assertEqual(13.0, result.data["available"])
        self.assertNotIn("subject_id", result.data)

    def test_identity_override_is_rejected_before_dispatch(self) -> None:
        with self.assertRaisesRegex(ToolGatewayRejected, "trusted session"):
            self.gateway.invoke(
                self.session,
                self.invocation(
                    "leave.get_own_balance",
                    {},
                    subject_id="sub_boris_002",
                ),
            )

    def test_expired_session_and_deadline_are_rejected(self) -> None:
        expired_session = self.session.model_copy(update={"expires_at": NOW})
        with self.assertRaisesRegex(ToolGatewayRejected, "session has expired"):
            self.gateway.invoke(
                expired_session,
                self.invocation("leave.get_own_balance", {}),
            )
        expired_invocation = self.invocation("leave.get_own_balance", {}).model_copy(
            update={"deadline": NOW}
        )
        with self.assertRaisesRegex(ToolGatewayRejected, "deadline has expired"):
            self.gateway.invoke(self.session, expired_invocation)

    def test_unknown_input_is_a_safe_validation_error(self) -> None:
        result = self.gateway.invoke(
            self.session,
            self.invocation("leave.get_own_balance", {"subject_id": "sub_boris_002"}),
        )
        self.assertEqual("failed", result.status)
        self.assertEqual("INVALID_OPERATION_INPUT", result.error.code)
        self.assertEqual("validation", result.error.category)
        self.assertNotIn("sub_boris_002", result.error.safe_message)

    def test_mutation_requires_approval_and_remains_idempotent(self) -> None:
        input_data = {
            "participant_subject_ids": ["sub_employee_002"],
            "title": "One-to-one",
            "starts_at": "2027-09-07T09:00:00+02:00",
            "ends_at": "2027-09-07T09:45:00+02:00",
            "time_zone": "Europe/Berlin",
            "idempotency_key": "idem_gateway_0001",
        }
        without_approval = self.invocation("calendar.create_event", input_data)
        with self.assertRaisesRegex(ToolGatewayRejected, "approval receipt"):
            self.gateway.invoke(self.session, without_approval)

        approved = self.invocation(
            "calendar.create_event",
            input_data,
            approval_receipt_id="apr_gateway_001",
        )
        first = self.gateway.invoke(self.session, approved)
        replay = self.gateway.invoke(self.session, approved)
        self.assertEqual("succeeded", first.status)
        self.assertEqual(first.data["event_id"], replay.data["event_id"])
        self.assertEqual(1, len(self.organization.idempotency_records))

    def test_unregistered_operation_and_version_are_rejected(self) -> None:
        with self.assertRaisesRegex(ToolGatewayRejected, "not registered"):
            self.gateway.invoke(self.session, self.invocation("shell.execute", {}))
        wrong_version = self.invocation("leave.get_own_balance", {}).model_copy(
            update={"contract_version": "2.0"}
        )
        with self.assertRaisesRegex(ToolGatewayRejected, "not supported"):
            self.gateway.invoke(self.session, wrong_version)

    def test_malformed_or_spoofed_connector_output_is_rejected(self) -> None:
        class BadHost:
            def __init__(self, source: str, data: dict[str, object]) -> None:
                self.source = source
                self.data = data

            def dispatch(self, session, invocation):
                return ConnectorResult(
                    invocation_id=invocation.invocation_id,
                    status="succeeded",
                    raw_data=self.data,
                    source_system=self.source,
                    observed_at=NOW,
                )

        invocation = self.invocation("leave.get_own_balance", {})
        spoofed = CanonicalToolGateway(
            BadHost("other-tenant-hr", {"secret": "raw vendor payload"}),
            clock=lambda: NOW,
        )
        with self.assertRaisesRegex(ToolGatewayRejected, "unexpected source"):
            spoofed.invoke(self.session, invocation)

        malformed = CanonicalToolGateway(
            BadHost("mock-hr-leave", {"secret": "raw vendor payload"}),
            clock=lambda: NOW,
        )
        with self.assertRaisesRegex(ToolGatewayRejected, "operation contract"):
            malformed.invoke(self.session, invocation)


if __name__ == "__main__":
    unittest.main()
