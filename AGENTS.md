# AGENTS.md

Instructions for AI coding agents working on Alias-DeId. Humans: see [README.md](README.md).

## What this project is

A pipeline that de-identifies financial data (SBA PPP loans, CFPB complaints) with deterministic, reversible AES-SIV aliases, so analysts can join and count records without seeing personal data. Requirements: [docs/brd.md](docs/brd.md). Design: [docs/technical-spec.md](docs/technical-spec.md). Column rules: [docs/pii-classification.md](docs/pii-classification.md).

## Layout

```
src/alias_deid/
  policies/*.toml     column classification + action per dataset: ppp, cfpb (the allow-list)
  policy.py           loads and validates policies
  keys.py             key ring, key ids, rotation
  masking.py          AES-SIV alias format, normalise, mask / unmask
  detect.py           regex detectors (+ optional Presidio), name widening, overlap resolution, scrub_text
  structured.py       names/addresses from CSV headers, XML/JSON fields, EDI and SWIFT segments
  lexicons/           bundled word lists (given names); not under data/, which .gitignore excludes
  clean.py            per-dataset cleaning rules, quarantine reason codes
  pipeline.py         read → clean → quarantine → dedupe → apply policy → reconcile
  demask.py           two-person unmasking with audit log
  logs.py             allow-list JSON logger
  sample.py           synthetic PPP- and CFPB-shaped data with injected mess and leaks
  train.py            trains the names/addresses spaCy model on the Gretel train split
  bench.py            accuracy benchmark on Gretel-format labelled data (BR-08 gate)
  cli.py              keygen, sample, run, scrub, bench
tests/                pytest; synthetic data only
docs/                 BRD, technical spec, PII classification matrix
```

## Commands

```bash
pip install -e ".[dev]"          # setup (Python 3.11+)
pytest -q                        # all tests
ruff check . && ruff format .    # lint + format (CI fails on either)
eval "$(alias-deid keygen --key-id dev)"
alias-deid sample --rows 2000 --out data/sample
alias-deid run data/sample/*.csv --out output
alias-deid bench --download --detectors regex,presidio   # needs internet + .[bench,ner]
```

Run `ruff check .`, `ruff format --check .` and `pytest -q` before every commit. All three must pass.

## Non-negotiable rules

1. **Never commit data or keys.** No raw, masked, quarantined or demasked files; no `ALIAS_DEID_KEYS` values. `.gitignore` covers `data/`, `output/`, `*.csv`, `*.parquet`, `*.jsonl`, `*.key`.
2. **Tests use synthetic data only.** Generate it with `alias_deid.sample`; never paste real PPP or CFPB rows into tests or docs.
3. **No personal data in logs.** Log through `logs.event()` only. To log a new field, add it to `SAFE_FIELDS` and make sure it can never hold a value from a `pii` column.
4. **No raw data to external services.** Detection runs locally. No calls to hosted LLM or NER APIs.
5. **Policies are allow-lists.** A `pii` or `special_category` column can never be `keep`. New columns are dropped unless listed.
6. **The alias format is a contract.** Changing `al1.<key id>.<ciphertext>`, normalisation, or how domains are bound breaks every existing alias. Do it only with a new version prefix (`al2`) and a migration plan.
7. **Every run must reconcile.** Do not weaken `rows_in == rows_out + rows_quarantined + duplicates_removed`.

## Conventions

- Python 3.11+, type hints, `from __future__ import annotations`, line length 100, ruff for lint and format.
- Standard library first; new runtime dependencies need a reason in the PR description.
- Quarantine reason codes look like `missing:<column>`, `bad_format:<column>`, `out_of_range:<column>`; they never contain values.
- Each requirement from the BRD (BR-xx, NFR-xx) has at least one test. Name the requirement in a comment next to the assertion.
- When behaviour changes, update `docs/technical-spec.md` (and the traceability table) and `README.md` in the same change.

## Commits

- Small commits, imperative subject line, body explains why.
- Do not add AI co-author trailers or tool or session links to commit messages.

## Roadmap context

v0.1 is built. Next is v0.2: CFPB loader, Presidio NER, accuracy benchmark on the Gretel synthetic finance PII dataset, with a gate of recall ≥ 95% for names and addresses on prose documents (decision D-01 in the BRD). Spark (v0.3) comes only after that gate passes.
