"""Accuracy benchmark for free-text PII detection (BRD BR-08).

Scores the detectors against a labelled dataset in the format of Gretel's
synthetic finance PII set (gretelai/synthetic_pii_finance_multilingual):
each record has `generated_text`, `language` and `pii_spans`, where
`pii_spans` is a list (or a JSON string of a list) of
`{"start": int, "end": int, "label": str}`.

How it scores
-------------
What matters for privacy is whether personal data ended up masked, not which
label the detector gave it. So scoring is label-agnostic:

- A gold span is **caught** when at least `coverage` (default 0.8) of its
  characters fall inside the union of predicted spans.
- **Recall** per gold label = caught / total.
- **Precision** = share of predicted spans that overlap any gold span.
  Gretel labels some non-personal values too (company, date, time), so
  precision is measured against all labels.

The gate (BR-08) requires recall >= 0.95 for names and street addresses.
Only aggregate counts are reported; no text from the dataset is written out.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .detect import Detector, RegexDetector, resolve_overlaps

DATASET_ID = "gretelai/synthetic_pii_finance_multilingual"

# BRD BR-08: these labels must reach the recall target.
GATE_LABELS = {
    "names": ("name", "first_name", "last_name"),
    "street_address": ("street_address",),
}
GATE_RECALL = 0.95

# BR-08 scope (decision 12 Dec 2026): the gate applies to prose and narrative
# documents, where free-text detection is used (complaint narratives, letters,
# forms, contracts). Machine-readable formats are reported separately; in
# Alias-DeId structured data is protected by column policies. Any document
# type not listed here counts as prose, so new types are held to the gate.
STRUCTURED_FORMATS = frozenset(
    t.lower()
    for t in (
        "CSV",
        "EDI",
        "FpML",
        "FIX Protocol",
        "SWIFT Message",
        "MT940",
        "BAI Format",
        "XBRL",
    )
)


def is_structured(document_type: str) -> bool:
    return document_type.strip().lower() in STRUCTURED_FORMATS


@dataclass(frozen=True)
class GoldSpan:
    start: int
    end: int
    label: str


@dataclass(frozen=True)
class Record:
    text: str
    language: str
    spans: tuple[GoldSpan, ...]
    document_type: str = ""


@dataclass
class LabelScore:
    label: str
    total: int = 0
    caught: int = 0

    @property
    def recall(self) -> float:
        return self.caught / self.total if self.total else 0.0


@dataclass
class BenchReport:
    detectors: list[str]
    language: str
    documents: int
    coverage: float
    labels: dict[str, dict] = field(default_factory=dict)
    predicted_spans: int = 0
    predicted_matching_gold: int = 0
    predicted_by_kind: dict[str, int] = field(default_factory=dict)
    precision: float = 0.0
    overall_recall: float = 0.0
    gate: dict[str, dict] = field(default_factory=dict)
    gate_passed: bool = False
    gate_scope: str = "prose"
    placeholders_excluded: int = 0
    gate_structured: dict[str, dict] = field(default_factory=dict)
    gate_all_types: dict[str, dict] = field(default_factory=dict)
    miss_shapes: dict[str, int] = field(default_factory=dict)
    gate_by_document_type: dict[str, dict] = field(default_factory=dict)


def parse_spans(raw) -> tuple[GoldSpan, ...]:
    """Accept a list of dicts or a JSON string of one."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = json.loads(raw) if raw.strip() else []
    spans = []
    for s in raw:
        if isinstance(s, str):
            s = json.loads(s)
        spans.append(GoldSpan(int(s["start"]), int(s["end"]), str(s["label"])))
    return tuple(spans)


def records_from_rows(
    rows: Iterable[dict],
    language: str | None = "English",
    doc_types: Sequence[str] | None = None,
) -> Iterator[Record]:
    """Yield records for one language (None = all), optionally only some document types.

    Document types match case-insensitively; '_' stands for a space ("SWIFT_Message").
    """

    def norm(s: str) -> str:
        return s.replace("_", " ").strip().lower()

    wanted = {norm(d) for d in doc_types} if doc_types else None
    for row in rows:
        lang = row.get("language") or ""
        if language and lang != language:
            continue
        if wanted is not None and norm(row.get("document_type") or "") not in wanted:
            continue
        text = row.get("generated_text") or ""
        if text:
            yield Record(
                text, lang, parse_spans(row.get("pii_spans")), row.get("document_type") or ""
            )


def load_parquet(paths: Sequence[Path]) -> Iterator[dict]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("install the bench extra: pip install 'alias-deid[bench]'") from exc
    wanted = ["generated_text", "language", "pii_spans", "document_type"]
    for p in paths:
        cols = [c for c in wanted if c in pq.read_schema(p).names]
        yield from pq.read_table(p, columns=cols).to_pylist()


def load_jsonl(paths: Sequence[Path]) -> Iterator[dict]:
    for p in paths:
        with Path(p).open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)


def download(split: str = "test", cache_dir: Path | None = None) -> list[Path]:  # pragma: no cover
    """Download one split's parquet file from Hugging Face.

    The dataset also ships per-language and 'combined' copies of each split
    (e.g. English_test-*.parquet, combined_test-*.parquet). Only the main
    file data/<split>-*.parquet is used, so no document is counted twice.
    """
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError("install the bench extra: pip install 'alias-deid[bench]'") from exc
    root = Path(
        snapshot_download(
            DATASET_ID,
            repo_type="dataset",
            allow_patterns=[f"data/{split}-*.parquet"],
            cache_dir=str(cache_dir) if cache_dir else None,
        )
    )
    files = sorted(root.glob(f"data/{split}-*.parquet"))
    if not files:
        raise RuntimeError(f"no parquet files for split {split!r} in {DATASET_ID}")
    return files


def shape(text: str) -> str:
    """Describe a string's format without its content.

    Digit runs become 9 repeated (up to 6), words become Aa / a / A, and
    punctuation and spacing are kept: "742 Evergreen Terrace, IL" -> "999 Aa Aa, A".
    """
    out = re.sub(r"\d+", lambda m: "9" * min(len(m.group()), 6), text)
    out = re.sub(r"[A-ZÀ-Ý][a-zà-ÿ'’-]+", "Aa", out)
    out = re.sub(r"[A-ZÀ-Ý]{2,}", "A", out)
    out = re.sub(r"[a-zà-ÿ'’-]+", "a", out)
    out = re.sub(r"[A-ZÀ-Ý]", "A", out)
    return out.replace("\n", "⏎")


# Synthetic documents sometimes keep template text such as "[Party Name]" and
# label it as PII. It is not personal data, so it is excluded from scoring and
# the number excluded is reported.
_PLACEHOLDER = re.compile(r"^\s*\[[^\[\]]{1,60}\]\s*$")


def _covered(span: GoldSpan, predicted: list[tuple[int, int]]) -> int:
    covered = 0
    for s, e in predicted:
        lo, hi = max(span.start, s), min(span.end, e)
        if hi > lo:
            covered += hi - lo
    return covered


def evaluate(
    records: Iterable[Record],
    detectors: Sequence[Detector],
    coverage: float = 0.8,
    language: str = "English",
    detector_names: Sequence[str] = ("regex",),
    limit: int | None = None,
    miss_labels: Sequence[str] = (),
) -> BenchReport:
    scores: dict[str, LabelScore] = {}
    by_kind: Counter[str] = Counter()
    n_docs = n_pred = n_pred_ok = n_placeholders = 0
    miss_shapes: Counter[str] = Counter()
    gate_lookup = {lbl: grp for grp, lbls in GATE_LABELS.items() for lbl in lbls}
    gate_counts: dict[str, Counter[str]] = {"prose": Counter(), "structured": Counter()}
    by_doc: dict[str, Counter[str]] = {}

    for rec in records:
        if limit is not None and n_docs >= limit:
            break
        n_docs += 1
        pred = resolve_overlaps(s for d in detectors for s in d.detect(rec.text))
        intervals = [(p.start, p.end) for p in pred]
        for p in pred:
            by_kind[p.kind] += 1
            n_pred += 1
            if any(p.start < g.end and g.start < p.end for g in rec.spans):
                n_pred_ok += 1
        for g in rec.spans:
            if g.end <= g.start:
                continue
            if _PLACEHOLDER.match(rec.text[g.start : g.end]):
                n_placeholders += 1  # template text such as "[Party Name]", not personal data
                continue
            sc = scores.setdefault(g.label, LabelScore(g.label))
            sc.total += 1
            got = _covered(g, intervals)
            hit = got >= coverage * (g.end - g.start)
            if hit:
                sc.caught += 1
            elif g.label in miss_labels:
                part = "none" if got == 0 else "partial"
                prefix = f"{g.label:15} " if len(miss_labels) > 1 else ""
                before = shape(rec.text[max(0, g.start - 12) : g.start]).replace("⏎", "⏎")
                miss_shapes[
                    f"{prefix}{part:7} {before[-10:]:>10} | {shape(rec.text[g.start : g.end])}"
                ] += 1
            grp = gate_lookup.get(g.label)
            if grp:
                scope = "structured" if is_structured(rec.document_type) else "prose"
                gate_counts[scope][f"{grp}_total"] += 1
                gate_counts[scope][f"{grp}_caught"] += int(hit)
            if grp and rec.document_type:
                c = by_doc.setdefault(rec.document_type, Counter())
                c[f"{grp}_total"] += 1
                c[f"{grp}_caught"] += int(hit)

    report = BenchReport(
        placeholders_excluded=n_placeholders,
        detectors=list(detector_names),
        language=language or "all",
        documents=n_docs,
        coverage=coverage,
        predicted_spans=n_pred,
        predicted_matching_gold=n_pred_ok,
        predicted_by_kind=dict(by_kind.most_common()),
        precision=round(n_pred_ok / n_pred, 4) if n_pred else 0.0,
    )
    total = sum(s.total for s in scores.values())
    caught = sum(s.caught for s in scores.values())
    report.overall_recall = round(caught / total, 4) if total else 0.0
    report.labels = {
        k: {"total": v.total, "caught": v.caught, "recall": round(v.recall, 4)}
        for k, v in sorted(scores.items(), key=lambda kv: -kv[1].total)
    }

    def gate_row(t: int, c: int) -> dict:
        r = c / t if t else 0.0
        return {
            "total": t,
            "caught": c,
            "recall": round(r, 4),
            "target": GATE_RECALL,
            "passed": bool(t) and r >= GATE_RECALL,
        }

    for group, labels in GATE_LABELS.items():
        report.gate[group] = gate_row(
            gate_counts["prose"][f"{group}_total"], gate_counts["prose"][f"{group}_caught"]
        )
        report.gate_structured[group] = gate_row(
            gate_counts["structured"][f"{group}_total"],
            gate_counts["structured"][f"{group}_caught"],
        )
        report.gate_all_types[group] = gate_row(
            sum(scores[lbl].total for lbl in labels if lbl in scores),
            sum(scores[lbl].caught for lbl in labels if lbl in scores),
        )
    report.gate_passed = all(g["passed"] for g in report.gate.values())
    report.miss_shapes = dict(miss_shapes.most_common(40 * max(1, len(miss_labels))))
    for doc_type, c in by_doc.items():
        report.gate_by_document_type[doc_type] = {
            grp: {
                "total": c[f"{grp}_total"],
                "recall": round(c[f"{grp}_caught"] / c[f"{grp}_total"], 4)
                if c[f"{grp}_total"]
                else None,
            }
            for grp in GATE_LABELS
        }
    return report


def to_markdown(report: BenchReport) -> str:
    lines = [
        f"## PII detection benchmark — {' + '.join(report.detectors)}",
        "",
        (
            f"{report.documents:,} {report.language} documents · span caught when "
            f"≥ {report.coverage:.0%} of its characters are masked · "
            f"{report.placeholders_excluded:,} template placeholders like [Party Name] excluded"
        ),
        "",
        "| Gate (BR-08, prose documents) | Spans | Caught | Recall | Target | Result |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for name, g in report.gate.items():
        result = "pass" if g["passed"] else "fail"
        lines.append(
            f"| {name} | {g['total']:,} | {g['caught']:,} | {g['recall']:.1%} | "
            f"{g['target']:.0%} | {result} |"
        )
    lines += [
        "",
        "| Reported, not gated | Names recall | Street-address recall |",
        "| --- | ---: | ---: |",
    ]
    for scope, rows in (
        ("Structured formats", report.gate_structured),
        ("All document types", report.gate_all_types),
    ):
        n, a = rows.get("names", {}), rows.get("street_address", {})

        def cell(x):
            return f"{x['recall']:.1%} of {x['total']:,}" if x.get("total") else "—"

        lines.append(f"| {scope} | {cell(n)} | {cell(a)} |")
    lines += [
        "",
        (
            f"Overall recall {report.overall_recall:.1%} · precision {report.precision:.1%} "
            f"({report.predicted_matching_gold:,} of {report.predicted_spans:,} predicted spans "
            "overlap a labelled span)"
        ),
        "",
        "| Label | Spans | Caught | Recall |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, s in report.labels.items():
        lines.append(f"| {label} | {s['total']:,} | {s['caught']:,} | {s['recall']:.1%} |")
    if report.gate_by_document_type:
        rows = sorted(
            report.gate_by_document_type.items(),
            key=lambda kv: -sum((v["total"] or 0) for v in kv[1].values()),
        )[:25]
        lines += [
            "",
            "Gate recall by document type (top 25 by labelled spans):",
            "",
            "| Document type | Names | Names recall | Addresses | Address recall |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for doc_type, v in rows:
            n, a = v["names"], v["street_address"]

            def pct(x):
                return "—" if x["recall"] is None else f"{x['recall']:.0%}"

            lines.append(f"| {doc_type} | {n['total']} | {pct(n)} | {a['total']} | {pct(a)} |")
    if report.miss_shapes:
        lines += [
            "",
            "Most common shapes of missed spans, with the 10 characters before them",
            "(no content, format only):",
            "",
            "```",
        ]
        lines += [f"{n:5}  {s}" for s, n in report.miss_shapes.items()]
        lines.append("```")
    return "\n".join(lines) + "\n"


def write_report(report: BenchReport, out_dir: Path, name: str) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    j = out_dir / f"{name}.json"
    m = out_dir / f"{name}.md"
    j.write_text(json.dumps(asdict(report), indent=2))
    m.write_text(to_markdown(report))
    return j, m


def build_detectors(names: Sequence[str]) -> list[Detector]:
    detectors: list[Detector] = []
    for n in names:
        if n == "regex":
            detectors.append(RegexDetector())
        elif n == "presidio":
            from .detect import PresidioDetector

            detectors.append(PresidioDetector())
        elif n == "trained":
            from .detect import TrainedNerDetector

            detectors.append(TrainedNerDetector())
        else:
            raise ValueError(f"unknown detector {n!r}; use regex, presidio or trained")
    return detectors
