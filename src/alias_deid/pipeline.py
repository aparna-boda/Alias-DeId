"""Single-machine pipeline: read → clean → quarantine → de-duplicate → mask → write → reconcile.

This is the reference implementation. The Spark job (next milestone) applies
the same policy and the same masking functions at scale, and its output is
checked against this one on a sample.
"""

from __future__ import annotations

import csv
import json
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import logs
from .clean import clean_cfpb_row, clean_ppp_row
from .detect import Detector, RegexDetector, scrub_text
from .masking import Masker
from .policy import Policy

CLEANERS = {"ppp": clean_ppp_row, "cfpb": clean_cfpb_row}


class ReconciliationError(Exception):
    pass


class SchemaError(Exception):
    pass


@dataclass
class RunReport:
    dataset: str
    key_id: str
    files: list[str]
    rows_in: int = 0
    rows_out: int = 0
    rows_quarantined: int = 0
    duplicates_removed: int = 0
    quarantine_reasons: dict[str, int] = field(default_factory=dict)
    masked_values: dict[str, int] = field(default_factory=dict)
    text_detections: dict[str, int] = field(default_factory=dict)
    columns_dropped: list[str] = field(default_factory=list)
    unknown_columns: list[str] = field(default_factory=list)
    reconciled: bool = False
    seconds: float = 0.0


def zip3(value: str) -> str:
    return value[:3] + "XX" if len(value) >= 3 else ""


def apply_policy(
    row: dict[str, str],
    policy: Policy,
    masker: Masker,
    out_cols: list[str],
    masked: Counter[str],
    detections: Counter[str],
    detectors: Sequence[Detector] = (RegexDetector(),),
) -> dict[str, str]:
    out: dict[str, str] = {}
    for col in out_cols:
        rule = policy.columns[col]
        value = row.get(col, "")
        if rule.action == "keep":
            out[col] = value
        elif rule.action == "mask":
            out[col] = masker.mask(value, rule.domain or col)
            if value:
                masked[col] += 1
        elif rule.action == "zip3":
            out[col] = zip3(value)
        elif rule.action == "scan_text":
            out[col], counts = scrub_text(value, masker, detectors)
            detections.update(counts)
    return out


def _read(paths: Iterable[Path], encoding: str):
    for path in paths:
        with path.open(newline="", encoding=encoding) as fh:
            reader = csv.DictReader(fh)
            yield path, reader.fieldnames or [], reader


def run(
    inputs: list[Path],
    policy: Policy,
    masker: Masker,
    out_dir: Path,
    encoding: str = "utf-8-sig",
    detectors: Sequence[Detector] | None = None,
) -> RunReport:
    """Run the pipeline. `detectors` scan free-text columns (default: regex rules)."""
    detectors = tuple(detectors) if detectors else (RegexDetector(),)
    start = time.monotonic()
    out_dir = Path(out_dir)
    (out_dir / "masked").mkdir(parents=True, exist_ok=True)
    (out_dir / "quarantine").mkdir(parents=True, exist_ok=True)
    cleaner = CLEANERS.get(policy.dataset)

    report = RunReport(policy.dataset, masker.active_key_id, [p.name for p in inputs])
    reasons: Counter[str] = Counter()
    masked: Counter[str] = Counter()
    detections: Counter[str] = Counter()
    seen: set[str] = set()

    masked_path = out_dir / "masked" / f"{policy.dataset}.csv"
    quarantine_path = out_dir / "quarantine" / f"{policy.dataset}_quarantine.csv"
    out_cols: list[str] | None = None
    q_writer = None

    with (
        masked_path.open("w", newline="", encoding="utf-8") as mf,
        quarantine_path.open("w", newline="", encoding="utf-8") as qf,
    ):
        m_writer = None
        for path, header, reader in _read(inputs, encoding):
            unknown = policy.unknown(header)
            if unknown and policy.unknown_columns == "fail":
                raise SchemaError(f"{path.name}: {len(unknown)} column(s) not in policy")
            report.unknown_columns = sorted(set(report.unknown_columns) | set(unknown))
            cols = policy.output_columns(header)
            if out_cols is None:
                out_cols = cols
                m_writer = csv.DictWriter(mf, fieldnames=out_cols)
                m_writer.writeheader()
                q_writer = csv.DictWriter(
                    qf, fieldnames=[*header, "_file", "_reasons"], extrasaction="ignore"
                )
                q_writer.writeheader()
            elif cols != out_cols:
                raise SchemaError(f"{path.name}: columns differ from the first file")
            logs.event("file_started", dataset=policy.dataset, file=path.name)

            for raw in reader:
                report.rows_in += 1
                if None in raw:  # more values than header columns
                    row, why = dict(raw), ["bad_format:extra_fields"]
                    row.pop(None, None)
                elif cleaner:
                    row, why = cleaner(raw, policy.required)
                else:
                    row, why = raw, []
                if why:
                    report.rows_quarantined += 1
                    reasons.update(why)
                    q_writer.writerow({**row, "_file": path.name, "_reasons": ";".join(why)})
                    continue
                if policy.dedupe_key:
                    key = row.get(policy.dedupe_key, "")
                    if key in seen:
                        report.duplicates_removed += 1
                        continue
                    seen.add(key)
                m_writer.writerow(
                    apply_policy(row, policy, masker, out_cols, masked, detections, detectors)
                )
                report.rows_out += 1

    report.columns_dropped = sorted(c for c, r in policy.columns.items() if r.action == "drop")
    report.quarantine_reasons = dict(reasons.most_common())
    report.masked_values = dict(masked)
    report.text_detections = dict(detections)
    report.reconciled = (
        report.rows_in == report.rows_out + report.rows_quarantined + report.duplicates_removed
    )
    report.seconds = round(time.monotonic() - start, 3)
    (out_dir / "run_report.json").write_text(json.dumps(asdict(report), indent=2))

    logs.event(
        "run_finished",
        dataset=report.dataset,
        rows_in=report.rows_in,
        rows_out=report.rows_out,
        rows_quarantined=report.rows_quarantined,
        duplicates_removed=report.duplicates_removed,
        reasons=report.quarantine_reasons,
        key_id=report.key_id,
        seconds=report.seconds,
        status="ok" if report.reconciled else "reconciliation_failed",
    )
    if not report.reconciled:
        raise ReconciliationError("rows in != rows out + quarantined + duplicates")
    return report
