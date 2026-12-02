"""Local atomic approval registry for the trusted execution boundary."""

import hashlib
import json
import threading
import unicodedata
from collections.abc import Callable
from datetime import datetime, timezone

from agentdsl.contracts import SessionContext

from .public import ActionPlan, ApprovalReceipt, RiskDecision


class ApprovalRejected(RuntimeError):
    pass


def _normalize_json(value):
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return [_normalize_json(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize_json(value[key]) for key in sorted(value)}
    return value


def canonical_plan_hash(plan: ActionPlan) -> str:
    document = plan.model_dump(mode="json")
    document["created_at"] = _canonical_datetime(plan.created_at)
    document["expires_at"] = _canonical_datetime(plan.expires_at)
    payload = json.dumps(
        _normalize_json(document),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _canonical_datetime(value: datetime) -> str:
    normalized = value.astimezone(timezone.utc).isoformat(timespec="seconds")
    return normalized.removesuffix("+00:00") + "Z"


class InMemoryApprovalRegistry:
    def __init__(
        self,
        receipts: tuple[ApprovalReceipt, ...] = (),
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._receipts = {receipt.approval_id: receipt for receipt in receipts}
        self._claims: dict[str, str] = {}
        self._lock = threading.Lock()

    def register(self, receipt: ApprovalReceipt) -> None:
        with self._lock:
            if receipt.approval_id in self._receipts:
                raise ApprovalRejected("approval receipt already exists")
            self._receipts[receipt.approval_id] = receipt

    def claim(
        self,
        receipt_id: str,
        plan: ActionPlan,
        risk: RiskDecision,
        session: SessionContext,
        execution_id: str,
    ) -> ApprovalReceipt:
        now = self._clock()
        with self._lock:
            receipt = self._receipts.get(receipt_id)
            if receipt is None:
                raise ApprovalRejected("approval receipt was not found")
            previous_execution = self._claims.get(receipt_id)
            if previous_execution is not None and previous_execution != execution_id:
                raise ApprovalRejected("approval receipt was already consumed")
            expected_hash = canonical_plan_hash(plan)
            if receipt.plan_hash != expected_hash:
                raise ApprovalRejected("approval does not match the canonical plan hash")
            if receipt.plan_id != plan.plan_id or risk.plan_id != plan.plan_id:
                raise ApprovalRejected("approval bundle references different plans")
            if not (
                receipt.tenant_id
                == risk.tenant_id
                == plan.tenant_id
                == session.tenant_id
            ):
                raise ApprovalRejected("approval bundle tenant mismatch")
            if not (
                receipt.approved_by
                == risk.actor_subject_id
                == plan.actor_subject_id
                == session.subject_id
            ):
                raise ApprovalRejected("approval bundle actor mismatch")
            if not (
                receipt.session_id == plan.session_id == session.session_id
            ):
                raise ApprovalRejected("approval bundle session mismatch")
            if plan.expires_at <= now or receipt.expires_at <= now:
                raise ApprovalRejected("plan or approval has expired")
            if receipt.approved_at > now or risk.evaluated_at > now:
                raise ApprovalRejected("approval bundle contains a future timestamp")
            if risk.decision != "require_approval" or risk.approval_level != "A1":
                raise ApprovalRejected("risk decision does not authorize A1 execution")
            self._claims[receipt_id] = execution_id
            return receipt
