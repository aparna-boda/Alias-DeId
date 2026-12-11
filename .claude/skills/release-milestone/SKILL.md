---
name: release-milestone
description: Close out an Alias-DeId milestone (v0.2, v0.3, ...) — verify checks, update spec, README and traceability, bump the version and tag. Use when the user says a milestone is done or asks to release.
---

# Release a milestone

1. **Confirm scope.** Read the Milestones table in `docs/technical-spec.md`. List each item for this version as done or not done. If anything is not done, stop and tell the user before releasing.
2. **Check gates.**
   - `ruff check .`, `ruff format --check .`, `pytest -q` all pass.
   - From v0.2: the accuracy benchmark meets recall ≥ 95% for names and addresses (BR-08). Report the numbers per PII type.
   - From v0.3: the parity test between Spark and the reference pipeline passes.
3. **Update docs.**
   - `docs/technical-spec.md`: change "planned" to "built" where true, update the traceability and milestones tables, bump the version line.
   - `README.md`: status line, roadmap checkboxes, requirements table, example output if it changed.
   - Only aggregate metrics in docs; never sample rows from real data.
4. **Bump the version** in `pyproject.toml` and `src/alias_deid/__init__.py`.
5. **Commit and tag.** Commit message `Release vX.Y: <one-line summary>`, no AI co-author trailers or session links. Tag `vX.Y` only after the user confirms.
