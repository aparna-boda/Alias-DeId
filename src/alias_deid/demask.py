"""Controlled unmasking for fraud reviewers.

Rules from the BRD:
- BR-09: only authorised reviewers can unmask, one record at a time.
- BR-10: every request needs a second person to approve it.
- BR-11: every request is written to an append-only audit log: who asked,
  who approved, which record, which field, when, and the outcome.

The audit log stores the record's alias, never the unmasked value.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import logs
from .masking import Masker


class DemaskDenied(Exception):
    pass


@dataclass
class DemaskRequest:
    request_id: str
    requester: str
    record_alias: str
    field: str
    domain: str
    reason: str
    approver: str | None = None


class DemaskService:
    def __init__(
        self,
        masker: Masker,
        reviewers: set[str],
        approvers: set[str],
        audit_log: Path,
    ) -> None:
        self._masker = masker
        self._reviewers = reviewers
        self._approvers = approvers
        self._audit = Path(audit_log)
        self._pending: dict[str, DemaskRequest] = {}

    def _write_audit(self, req: DemaskRequest, outcome: str) -> None:
        self._audit.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "request_id": req.request_id,
            "requester": req.requester,
            "approver": req.approver,
            "record_alias": req.record_alias,
            "field": req.field,
            "reason": req.reason,
            "outcome": outcome,
        }
        with self._audit.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        logs.event(
            "demask_" + outcome,
            request_id=req.request_id,
            requester=req.requester,
            approver=req.approver,
            field=req.field,
        )

    def request(
        self, requester: str, record_alias: str, field: str, domain: str, reason: str
    ) -> str:
        req = DemaskRequest(uuid.uuid4().hex[:12], requester, record_alias, field, domain, reason)
        if requester not in self._reviewers:
            self._write_audit(req, "denied_not_reviewer")
            raise DemaskDenied("requester is not an authorised reviewer")
        if not reason.strip():
            self._write_audit(req, "denied_no_reason")
            raise DemaskDenied("a reason is required")
        self._pending[req.request_id] = req
        self._write_audit(req, "requested")
        return req.request_id

    def approve_and_reveal(self, request_id: str, approver: str, alias: str) -> str:
        req = self._pending.get(request_id)
        if req is None:
            raise DemaskDenied("unknown or already used request")
        req.approver = approver
        if approver == req.requester:
            self._write_audit(req, "denied_self_approval")
            raise DemaskDenied("the requester cannot approve their own request")
        if approver not in self._approvers:
            self._write_audit(req, "denied_not_approver")
            raise DemaskDenied("approver is not authorised")
        del self._pending[request_id]  # one request, one reveal
        value = self._masker.unmask(alias, req.domain)
        self._write_audit(req, "revealed")
        return value
