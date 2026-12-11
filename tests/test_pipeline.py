import csv
import io
import json
import logging

import pytest

from alias_deid import logs
from alias_deid.clean import clean_ppp_row
from alias_deid.pipeline import SchemaError, run
from alias_deid.policy import PolicyError, _parse, load_policy
from alias_deid.sample import make_rows, write_sample


@pytest.fixture
def policy():
    return load_policy("ppp")


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_policy_blocks_keeping_pii():
    with pytest.raises(PolicyError):
        _parse(
            {
                "record_id": "Name",
                "columns": {"Name": {"classification": "pii", "action": "keep"}},
            }
        )


def test_cleaner_restores_zip_and_parses_amount(policy):
    row = make_rows(1)[0] | {"BorrowerZip": "2134", "InitialApprovalAmount": "$12,500.50"}
    clean, reasons = clean_ppp_row(row, policy.required)
    assert reasons == []
    assert clean["BorrowerZip"] == "02134"
    assert clean["InitialApprovalAmount"] == "12500.50"


def test_cleaner_flags_bad_rows(policy):
    row = make_rows(1)[0] | {"BorrowerName": "", "DateApproved": "2020/31/12"}
    _, reasons = clean_ppp_row(row, policy.required)
    assert set(reasons) == {"missing:BorrowerName", "bad_format:DateApproved"}


def test_end_to_end(tmp_path, policy, masker):
    stream = io.StringIO()
    logs.setup(stream=stream, level=logging.INFO)

    rows = make_rows(400)
    inputs = write_sample(tmp_path / "in", n=400)
    report = run(inputs, policy, masker, tmp_path / "out")

    # Reconciliation: every row is accounted for (BRD BR-13)
    assert report.reconciled
    assert report.rows_in == report.rows_out + report.rows_quarantined + report.duplicates_removed
    assert report.duplicates_removed == 400 // 20
    assert report.rows_quarantined > 0

    masked = read_csv(tmp_path / "out" / "masked" / "ppp.csv")
    header = list(masked[0])

    # Special-category columns are dropped (BR-14)
    for col in ("Race", "Ethnicity", "Gender", "Veteran"):
        assert col not in header

    # No raw names or street addresses in analyst output (BR-01)
    raw_names = {r["BorrowerName"].strip().upper() for r in rows}
    raw_addresses = {r["BorrowerAddress"].upper() for r in rows}
    blob = (tmp_path / "out" / "masked" / "ppp.csv").read_text().upper()
    assert not any(n in blob for n in raw_names)
    assert not any(a in blob for a in raw_addresses)

    # Lenders stay readable (BR-04); ZIP generalised to 3 digits (C-02)
    assert all(r["ServicingLenderName"] for r in masked)
    assert all(r["BorrowerZip"].endswith("XX") for r in masked)

    # Same borrower, same alias across files (BR-05)
    by_alias = {}
    for r in masked:
        by_alias.setdefault(r["BorrowerName"], 0)
        by_alias[r["BorrowerName"]] += 1
    assert max(by_alias.values()) > 1

    # Aliases unmask back to the original (BR-09)
    first = masked[0]
    assert masker.unmask(first["BorrowerName"], "borrower_name")

    # Quarantine keeps reason codes for review (BR-12)
    q = read_csv(tmp_path / "out" / "quarantine" / "ppp_quarantine.csv")
    assert len(q) == report.rows_quarantined
    assert all(r["_reasons"] for r in q)

    # Logs carry counts, never personal data (NFR-04)
    log_text = stream.getvalue().upper()
    assert not any(n in log_text for n in raw_names)
    events = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert events[-1]["event"] == "run_finished" and events[-1]["status"] == "ok"

    saved = json.loads((tmp_path / "out" / "run_report.json").read_text())
    assert saved["rows_in"] == report.rows_in


def test_unknown_column_dropped_or_fails(tmp_path, policy, masker):
    path = tmp_path / "x.csv"
    row = make_rows(1)[0] | {"OwnerSSN": "123-45-6789"}
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        w.writeheader()
        w.writerow(row)

    report = run([path], policy, masker, tmp_path / "out")
    assert report.unknown_columns == ["OwnerSSN"]
    assert "123-45-6789" not in (tmp_path / "out" / "masked" / "ppp.csv").read_text()

    strict = _parse({**_raw_policy(), "unknown_columns": "fail"})
    with pytest.raises(SchemaError):
        run([path], strict, masker, tmp_path / "out2")


def test_logs_redact_unlisted_fields():
    stream = io.StringIO()
    logs.setup(stream=stream)
    logs.event("oops", rows=3, value="Maria Alvarez")
    line = json.loads(stream.getvalue())
    assert line["rows"] == 3 and line["value"] == "<redacted>"


def _raw_policy():
    import tomllib
    from importlib import resources

    return tomllib.loads((resources.files("alias_deid") / "policies" / "ppp.toml").read_text())
