"""CFPB complaints end to end. All complaints are invented."""

import csv
import io
import json
import logging

import pytest

from alias_deid import logs
from alias_deid.clean import clean_cfpb_row
from alias_deid.pipeline import run
from alias_deid.policy import load_policy
from alias_deid.sample import make_cfpb_rows, write_cfpb_sample


@pytest.fixture
def policy():
    return load_policy("cfpb")


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_cleaner_accepts_cfpb_zip_forms(policy):
    row = make_cfpb_rows(1)[0][0]
    for raw, expected in (("02134", "02134"), ("021XX", "021XX"), ("021xx", "021XX"), ("", "")):
        clean, reasons = clean_cfpb_row(row | {"ZIP code": raw}, policy.required)
        assert reasons == [] and clean["ZIP code"] == expected
    _, reasons = clean_cfpb_row(row | {"ZIP code": "9X1"}, policy.required)
    assert reasons == ["bad_format:ZIP code"]


def test_end_to_end(tmp_path, policy, masker):
    stream = io.StringIO()
    logs.setup(stream=stream, level=logging.INFO)
    inputs, leaked = write_cfpb_sample(tmp_path / "in", n=400)
    assert len(leaked) > 50  # the sample really does leak identifiers past XXXX

    report = run(inputs, policy, masker, tmp_path / "out")

    # BR-13 reconciliation, BR-12 quarantine with reasons
    assert report.reconciled
    assert report.duplicates_removed > 0 and report.rows_quarantined > 0
    q = read_csv(tmp_path / "out" / "quarantine" / "cfpb_quarantine.csv")
    assert all(r["_reasons"] for r in q)

    out_path = tmp_path / "out" / "masked" / "cfpb.csv"
    masked = read_csv(out_path)
    blob = out_path.read_text()

    # BR-06: no identifier that slipped past CFPB's scrubbing survives in the output
    survivors = [v for v in leaked if v in blob]
    assert survivors == []
    assert report.text_detections  # detections are counted per type

    # BR-14: Tags (age 62+, military status) dropped; ZIP cut to 3 digits (C-02)
    assert "Tags" not in masked[0]
    assert all(r["ZIP code"] in ("",) or r["ZIP code"].endswith("XX") for r in masked)

    # BR-04: companies stay readable; complaint IDs are masked
    assert all(r["Company"] for r in masked)
    assert all(r["Complaint ID"].startswith("al1.k1.") for r in masked)

    # CFPB's own placeholders and amounts are left alone (no needless over-masking)
    narratives = [
        r["Consumer complaint narrative"] for r in masked if r["Consumer complaint narrative"]
    ]
    assert any("XX/XX/XXXX" in n for n in narratives)
    assert any("{$" in n for n in narratives)

    # NFR-04: nothing leaked appears in logs or the run report
    side = stream.getvalue() + (tmp_path / "out" / "run_report.json").read_text()
    assert [v for v in leaked if v in side] == []
    assert json.loads((tmp_path / "out" / "run_report.json").read_text())["dataset"] == "cfpb"
