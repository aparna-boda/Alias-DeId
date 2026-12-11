"""Command line: keygen, sample, run, scrub."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import logs
from .detect import scrub_text
from .keys import KeyRing, KeyRingError, generate_key
from .masking import Masker
from .pipeline import ReconciliationError, SchemaError, run
from .policy import PolicyError, load_policy
from .sample import write_sample


def _masker() -> Masker:
    return Masker(KeyRing.from_env())


def cmd_keygen(args: argparse.Namespace) -> int:
    print(f'export ALIAS_DEID_KEYS="{args.key_id}:{generate_key()}"')
    print(f'export ALIAS_DEID_ACTIVE_KEY="{args.key_id}"')
    print("# Keep this secret. Never commit it.", file=sys.stderr)
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    for p in write_sample(Path(args.out), n=args.rows, seed=args.seed):
        print(p)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy)
    inputs = [Path(p) for p in args.inputs]
    report = run(inputs, policy, _masker(), Path(args.out))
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
    s.set_defaults(func=cmd_sample)

    r = sub.add_parser("run", help="clean, quarantine, de-duplicate and mask CSV files")
    r.add_argument("inputs", nargs="+")
    r.add_argument("--policy", default="ppp")
    r.add_argument("--out", default="output")
    r.set_defaults(func=cmd_run)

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
