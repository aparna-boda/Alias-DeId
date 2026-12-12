"""Training pipeline on invented documents. Skipped when spaCy is not installed."""

import json
import random

import pytest

spacy = pytest.importorskip("spacy")

from alias_deid import bench, train
from alias_deid.cli import main

from .test_bench import doc

FIRST = ["Torvald", "Leah", "Omar", "Priya", "Grace", "Diego", "Ruth", "Chen"]
LAST = ["Ekk", "Kim", "Haddad", "Nguyen", "Ito", "Brown", "Patel", "Smith"]
STREETS = ["12 Oak Rd", "48 Harbor Lane", "9 Pine Street", "77 Bay Vista"]


def synthetic_rows(n, seed=1):
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        rows.append(
            doc(
                ("The loan for ", None),
                (name, "name"),
                (" was approved. Send the papers to ", None),
                (rng.choice(STREETS), "street_address"),
                (" and to ", None),
                ("[Party Name]", "name"),
                (".", None),
            )
        )
    return rows


def test_to_docs_maps_labels_and_skips_placeholders():
    nlp = spacy.blank("en")
    docs, stats = train.to_docs(bench.records_from_rows(synthetic_rows(3)), nlp)
    assert stats["kept_PERSON"] == 3 and stats["kept_ADDRESS"] == 3
    assert stats["skipped_placeholder"] == 3
    assert {e.label_ for e in docs[0].ents} == {"PERSON", "ADDRESS"}


def test_train_and_detect_end_to_end(tmp_path, monkeypatch):
    data = tmp_path / "train.jsonl"
    data.write_text("\n".join(json.dumps(r) for r in synthetic_rows(60)))
    out = tmp_path / "ner"
    assert main(["train-ner", "--data", str(data), "--max-steps", "30", "--out", str(out)]) == 0
    model = out / "model" / "model-best"
    assert model.exists()

    # BR-08: the trained model plugs into the detector stack and the benchmark
    monkeypatch.setenv("ALIAS_DEID_NER_MODEL", str(model))
    detectors = bench.build_detectors(["trained"])
    report = bench.evaluate(bench.records_from_rows(synthetic_rows(10, seed=2)), detectors)
    assert report.documents == 10
    assert report.placeholders_excluded == 10


def test_spans_trimmed_of_edge_whitespace_and_punctuation():
    rows = [
        doc(
            ("Pay ", None),
            ("Leah Kim,\n", "name"),
            ("now. Ship to ", None),
            ("(9 Elm St)", "street_address"),
        )
    ]
    docs, stats = train.to_docs(bench.records_from_rows(rows), spacy.blank("en"))
    assert [e.text for e in docs[0].ents] == ["Leah Kim", "9 Elm St"]
    assert stats["kept_PERSON"] == 1 and stats["kept_ADDRESS"] == 1
