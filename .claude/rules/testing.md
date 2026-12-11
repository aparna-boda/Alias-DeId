---
paths:
  - "tests/**/*.py"
---

# Testing rules

- Synthetic data only: `alias_deid.sample.make_rows`, `add_mess`, `write_sample`, or invented strings. Never real PPP or CFPB rows.
- Use the fixed test keys from `tests/conftest.py`; never generate random keys inside a test, so failures reproduce.
- Name the BRD requirement an assertion proves in a short comment, e.g. `# BR-13 reconciliation`.
- Privacy tests assert absence: no raw name, address or identifier in masked output, logs, run report or audit log.
- Use `tmp_path` for every file a test writes.
- After adding tests, update the traceability table in `docs/technical-spec.md`.
