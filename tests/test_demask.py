import json

import pytest

from alias_deid.demask import DemaskDenied, DemaskService


@pytest.fixture
def service(masker, tmp_path):
    return DemaskService(
        masker,
        reviewers={"ravi", "sana"},
        approvers={"meera", "sana"},
        audit_log=tmp_path / "audit.jsonl",
    )


def audit(tmp_path):
    return [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]


def test_two_person_reveal(service, masker, tmp_path):
    alias = masker.mask("Maria Alvarez", "borrower_name")
    rid = service.request("ravi", "al1.k1.rec", "BorrowerName", "borrower_name", "Case 41")
    assert service.approve_and_reveal(rid, "meera", alias) == "MARIA ALVAREZ"

    entries = audit(tmp_path)
    assert [e["outcome"] for e in entries] == ["requested", "revealed"]
    assert entries[-1]["approver"] == "meera"
    assert "MARIA" not in (tmp_path / "audit.jsonl").read_text().upper()


def test_self_approval_denied(service, masker, tmp_path):
    alias = masker.mask("x", "borrower_name")
    rid = service.request("sana", "al1.k1.rec", "BorrowerName", "borrower_name", "Case 7")
    with pytest.raises(DemaskDenied):
        service.approve_and_reveal(rid, "sana", alias)
    assert audit(tmp_path)[-1]["outcome"] == "denied_self_approval"


def test_non_reviewer_denied(service, tmp_path):
    with pytest.raises(DemaskDenied):
        service.request("intern", "al1.k1.rec", "BorrowerName", "borrower_name", "curious")
    assert audit(tmp_path)[-1]["outcome"] == "denied_not_reviewer"


def test_request_used_once(service, masker):
    alias = masker.mask("x", "borrower_name")
    rid = service.request("ravi", "al1.k1.rec", "BorrowerName", "borrower_name", "Case 9")
    service.approve_and_reveal(rid, "meera", alias)
    with pytest.raises(DemaskDenied):
        service.approve_and_reveal(rid, "meera", alias)
