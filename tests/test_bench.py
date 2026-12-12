"""Benchmark scoring tests. All documents are invented, in Gretel's format."""

import json

import pytest

from alias_deid import bench
from alias_deid.cli import main
from alias_deid.detect import RegexDetector, Span


def doc(*parts, language="English", as_json=False):
    """Build a record from (text, label-or-None) parts so offsets are always right."""
    text, spans, pos = "", [], 0
    for chunk, label in parts:
        if label:
            spans.append({"start": pos, "end": pos + len(chunk), "label": label})
        text += chunk
        pos += len(chunk)
    return {
        "generated_text": text,
        "language": language,
        "pii_spans": json.dumps(spans) if as_json else spans,
    }


ROWS = [
    doc(
        ("Dear ", None),
        ("Maria Alvarez", "name"),
        (", contact ", None),
        ("m.alvarez@example.com", "email"),
        (" or ", None),
        ("(555) 201-7788", "phone_number"),
        (".", None),
    ),
    doc(
        ("Card ", None),
        ("4111 1111 1111 1111", "credit_card_number"),
        (" was billed at ", None),
        ("12 Harbor Lane", "street_address"),
        (".", None),
        as_json=True,
    ),
    doc(("Payment approved for ", None), ("Torvald Ekk", "name"), (" today.", None)),
    doc(("Hola ", None), ("Juan Pérez", "name"), language="Spanish"),
]


def test_parse_spans_accepts_list_and_json_string():
    a = bench.parse_spans([{"start": 0, "end": 3, "label": "name"}])
    b = bench.parse_spans('[{"start": 0, "end": 3, "label": "name"}]')
    assert a == b == (bench.GoldSpan(0, 3, "name"),)
    assert bench.parse_spans(None) == ()
    assert bench.parse_spans("") == ()


def test_language_filter():
    assert len(list(bench.records_from_rows(ROWS, language="English"))) == 3
    assert len(list(bench.records_from_rows(ROWS, language=None))) == 4


def test_regex_baseline_scores():
    records = bench.records_from_rows(ROWS, language="English")
    report = bench.evaluate(records, [RegexDetector()])

    assert report.documents == 3
    labels = report.labels
    # Structured identifiers are caught by regex
    assert labels["email"]["recall"] == 1.0
    assert labels["phone_number"]["recall"] == 1.0
    assert labels["credit_card_number"]["recall"] == 1.0
    # Street addresses have their own regex; names only after a cue word ("Dear")
    assert labels["street_address"]["recall"] == 1.0
    assert labels["name"]["recall"] == 0.5
    # BR-08 gate fails on regex alone because of names
    assert report.gate["street_address"]["passed"] is True
    assert report.gate["names"]["passed"] is False
    assert report.gate_passed is False
    # Every predicted span hits a labelled span
    assert report.precision == 1.0


class FakeNer:
    """Stands in for Presidio: marks given substrings as PERSON / LOCATION."""

    def __init__(self, targets):
        self.targets = targets

    def detect(self, text):
        out = []
        for t, kind in self.targets:
            i = text.find(t)
            if i >= 0:
                out.append(Span(i, i + len(t), kind, 10))
        return out


def test_gate_passes_when_names_and_addresses_caught():
    ner = FakeNer(
        [("Maria Alvarez", "PERSON"), ("Torvald Ekk", "PERSON"), ("12 Harbor Lane", "LOCATION")]
    )
    report = bench.evaluate(bench.records_from_rows(ROWS), [RegexDetector(), ner])
    # BR-08 gate passes once names and addresses are caught
    assert report.gate["names"]["recall"] == 1.0
    assert report.gate["street_address"]["recall"] == 1.0
    assert report.gate_passed is True
    assert report.overall_recall == 1.0


def test_partial_coverage_below_threshold_is_a_miss():
    ner = FakeNer([("Torv", "PERSON")])  # 4 of 11 characters
    report = bench.evaluate(bench.records_from_rows(ROWS), [ner])
    assert report.labels["name"]["caught"] == 0
    loose = bench.evaluate(bench.records_from_rows(ROWS), [ner], coverage=0.3)
    assert loose.labels["name"]["caught"] == 1


def test_false_positive_lowers_precision():
    rows = [doc(("Invoice ", None), ("Acme Ltd", "company"), (" paid on account 77881234.", None))]
    report = bench.evaluate(bench.records_from_rows(rows), [RegexDetector()])
    assert report.predicted_spans == 1
    assert report.precision == 0.0


def test_limit():
    report = bench.evaluate(
        bench.records_from_rows(ROWS, language=None), [RegexDetector()], limit=1
    )
    assert report.documents == 1


def test_report_has_no_document_text(tmp_path):
    report = bench.evaluate(bench.records_from_rows(ROWS), [RegexDetector()])
    j, m = bench.write_report(report, tmp_path, "bench_regex")
    blob = (j.read_text() + m.read_text()).lower()
    for secret in ("maria", "alvarez", "example.com", "4111", "harbor"):
        assert secret not in blob
    assert "| names |" in m.read_text()


def test_cli_bench_on_local_jsonl(tmp_path, capsys):
    data = tmp_path / "gretel_sample.jsonl"
    data.write_text("\n".join(json.dumps(r) for r in ROWS))
    code = main(["bench", "--data", str(data), "--out", str(tmp_path / "out")])
    assert code == 0
    assert "PII detection benchmark" in capsys.readouterr().out
    assert (tmp_path / "out" / "bench_regex.json").exists()
    # With the gate enforced, regex alone fails BR-08
    assert main(["bench", "--data", str(data), "--enforce-gate", "--out", str(tmp_path)]) == 1


def test_unknown_detector():
    with pytest.raises(ValueError):
        bench.build_detectors(["gpt"])


def test_shape_hides_content():
    assert bench.shape("742 Evergreen Terrace, Springfield, IL 62704") == "999 Aa Aa, Aa, A 99999"
    assert bench.shape("Apt 4b\nNew York") == "Aa 9a⏎Aa Aa"


def test_miss_shapes_reported_without_text(tmp_path):
    rows = [doc(("Visit ", None), ("Flat 2, Rose Court", "street_address"), (" soon", None))]
    report = bench.evaluate(
        bench.records_from_rows(rows), [RegexDetector()], miss_labels=["street_address"]
    )
    # Shape of the 10 characters before the span, then the span's own shape
    assert report.miss_shapes == {"none           Aa  | Aa 9, Aa Aa": 1}
    _, m = bench.write_report(report, tmp_path, "x")
    assert "Rose" not in m.read_text()


def test_gate_recall_by_document_type():
    rows = [
        doc(("Dear ", None), ("Leah Kim", "name"), (",", None)) | {"document_type": "Letter"},
        doc(("<Party>", None), ("Torvald Ekk", "name"), ("</Party>", None))
        | {"document_type": "FpML"},
    ]
    report = bench.evaluate(bench.records_from_rows(rows), [RegexDetector()])
    assert report.gate_by_document_type["Letter"]["names"] == {"total": 1, "recall": 1.0}
    assert report.gate_by_document_type["FpML"]["names"] == {"total": 1, "recall": 0.0}
    assert report.gate_by_document_type["FpML"]["street_address"]["recall"] is None


def test_document_type_filter():
    rows = [
        doc(("Dear ", None), ("Leah Kim", "name")) | {"document_type": "Email"},
        doc(("N1*BT*", None), ("Leah Kim", "name")) | {"document_type": "EDI"},
    ]
    only = list(bench.records_from_rows(rows, doc_types=["edi"]))
    assert [r.document_type for r in only] == ["EDI"]
    rows[0]["document_type"] = "SWIFT Message"
    only = list(bench.records_from_rows(rows, doc_types=["swift_message"]))
    assert [r.document_type for r in only] == ["SWIFT Message"]


def test_gate_covers_prose_only():
    # BR-08 scope: structured formats are reported but do not count toward the gate
    rows = [
        doc(("Dear ", None), ("Leah Kim", "name"), (",", None)) | {"document_type": "Email"},
        doc(("35=D|448=", None), ("lk", "name"), ("|", None)) | {"document_type": "FIX Protocol"},
    ]
    report = bench.evaluate(bench.records_from_rows(rows), [RegexDetector()])
    assert report.gate["names"] == {
        "total": 1,
        "caught": 1,
        "recall": 1.0,
        "target": 0.95,
        "passed": True,
    }
    assert report.gate_structured["names"]["recall"] == 0.0
    assert report.gate_all_types["names"]["recall"] == 0.5
    assert bench.is_structured("swift message") and not bench.is_structured("ISDA Definition")


def test_template_placeholders_excluded_and_counted():
    rows = [
        doc(("Signed: ", None), ("[Party Name]", "name"), (" and ", None), ("Leah Kim", "name"))
    ]
    report = bench.evaluate(bench.records_from_rows(rows), [RegexDetector()])
    assert report.placeholders_excluded == 1
    assert report.labels["name"]["total"] == 1
