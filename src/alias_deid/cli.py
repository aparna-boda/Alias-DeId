"""Command line: keygen, sample, run, scrub, bench."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import bench, logs
from .detect import scrub_text
from .keys import KeyRing, KeyRingError, generate_key
from .masking import Masker
from .pipeline import ReconciliationError, SchemaError, run
from .policy import PolicyError, load_policy
from .sample import write_cfpb_sample, write_sample


def _masker() -> Masker:
    return Masker(KeyRing.from_env())


def cmd_keygen(args: argparse.Namespace) -> int:
    print(f'export ALIAS_DEID_KEYS="{args.key_id}:{generate_key()}"')
    print(f'export ALIAS_DEID_ACTIVE_KEY="{args.key_id}"')
    print("# Keep this secret. Never commit it.", file=sys.stderr)
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    if args.dataset == "cfpb":
        paths, _ = write_cfpb_sample(Path(args.out), n=args.rows)
    else:
        paths = write_sample(Path(args.out), n=args.rows, seed=args.seed)
    for p in paths:
        print(p)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy)
    inputs = [Path(p) for p in args.inputs]
    names = [n.strip() for n in args.detectors.split(",") if n.strip()]
    report = run(inputs, policy, _masker(), Path(args.out), detectors=bench.build_detectors(names))
    print(
        json.dumps(
            {
                k: getattr(report, k)
                for k in (
                    "rows_in",
                    "rows_out",
                    "rows_quarantined",
                    "duplicates_removed",
                    "reconciled",
                )
            },
            indent=2,
        )
    )
    return 0


def cmd_scrub(args: argparse.Namespace) -> int:
    text, counts = scrub_text(sys.stdin.read(), _masker())
    sys.stdout.write(text)
    print(json.dumps(dict(counts)), file=sys.stderr)
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    if args.download:
        paths = bench.download(split=args.split)
    elif args.data:
        paths = [Path(p) for p in args.data]
    else:
        print("error: give --data FILES or --download", file=sys.stderr)
        return 2
    rows = bench.load_jsonl(paths) if paths[0].suffix == ".jsonl" else bench.load_parquet(paths)
    language = None if args.language == "all" else args.language
    names = [n.strip() for n in args.detectors.split(",") if n.strip()]
    report = bench.evaluate(
        bench.records_from_rows(
            rows,
            language=language,
            doc_types=[d.strip() for d in args.doc_types.split(",")] if args.doc_types else None,
        ),
        bench.build_detectors(names),
        coverage=args.coverage,
        language=args.language,
        detector_names=names,
        limit=args.limit,
        miss_labels=[s.strip() for s in (args.miss_shapes or "").split(",") if s.strip()],
    )
    _, md = bench.write_report(report, Path(args.out), "bench_" + "_".join(names))
    print(md.read_text())
    return 0 if (report.gate_passed or not args.enforce_gate) else 1


def cmd_train_ner(args: argparse.Namespace) -> int:
    from . import train

    if not (args.download or args.data):
        print("error: give --data FILES or --download", file=sys.stderr)
        return 2
    paths = bench.download(split="train") if args.download else [Path(p) for p in args.data]
    rows = bench.load_jsonl(paths) if paths[0].suffix == ".jsonl" else bench.load_parquet(paths)
    records = train.sample(bench.records_from_rows(rows, language=args.language), args.limit)
    model, stats = train.train(
        records,
        Path(args.out),
        max_epochs=args.epochs,
        max_steps=args.max_steps,
        patience=args.patience,
    )
    print(json.dumps(dict(stats), indent=2))
    print(f"model: {model}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="alias-deid", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    k = sub.add_parser("keygen", help="print a new masking key as shell exports")
    k.add_argument("--key-id", default="k1")
    k.set_defaults(func=cmd_keygen)

    s = sub.add_parser("sample", help="write synthetic PPP-shaped files with real-world mess")
    s.add_argument("--out", default="data/sample")
    s.add_argument("--rows", type=int, default=1000)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--dataset", choices=["ppp", "cfpb"], default="ppp")
    s.set_defaults(func=cmd_sample)

    r = sub.add_parser("run", help="clean, quarantine, de-duplicate and mask CSV files")
    r.add_argument("inputs", nargs="+")
    r.add_argument("--policy", default="ppp")
    r.add_argument("--out", default="output")
    r.add_argument(
        "--detectors", default="regex", help="for free-text columns: regex,presidio,trained"
    )
    r.set_defaults(func=cmd_run)

    b = sub.add_parser("bench", help="measure detection recall/precision on labelled data")
    b.add_argument("--data", nargs="+", help="local .parquet or .jsonl files in Gretel format")
    b.add_argument("--download", action="store_true", help=f"download {bench.DATASET_ID}")
    b.add_argument("--split", default="test")
    b.add_argument("--language", default="English", help="a language name, or 'all'")
    b.add_argument("--detectors", default="regex", help="comma list: regex,presidio")
    b.add_argument("--doc-types", help="comma list of Gretel document types to include")
    b.add_argument("--coverage", type=float, default=0.8)
    b.add_argument("--limit", type=int, default=None)
    b.add_argument("--out", default="output/bench")
    b.add_argument(
        "--miss-shapes",
        metavar="LABEL",
        help="comma list of labels: show format shapes of their missed spans",
    )
    b.add_argument("--enforce-gate", action="store_true", help="exit 1 if BR-08 gate fails")
    b.set_defaults(func=cmd_bench)

    t = sub.add_parser("train-ner", help="train a names/addresses model on the Gretel train split")
    t.add_argument("--data", nargs="+", help="local .parquet or .jsonl files (train split only)")
    t.add_argument("--download", action="store_true", help="download the train split")
    t.add_argument("--language", default="English")
    t.add_argument(
        "--limit", type=int, default=None, help="train on a random sample of N docs (0 = all)"
    )
    t.add_argument("--epochs", type=int, default=3)
    t.add_argument("--max-steps", type=int, default=0)
    t.add_argument("--patience", type=int, default=2000, help="stop after N steps without gain")
    t.add_argument("--out", default="output/ner")
    t.set_defaults(func=cmd_train_ner)

    c = sub.add_parser("scrub", help="mask PII in free text read from stdin")
    c.set_defaults(func=cmd_scrub)
    return p


def main(argv: list[str] | None = None) -> int:
    logs.setup()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (KeyRingError, PolicyError, SchemaError, ReconciliationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
