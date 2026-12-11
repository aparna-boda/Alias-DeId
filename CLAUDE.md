@AGENTS.md

## Claude Code specifics

- Topic rules live in `.claude/rules/`. `privacy.md` always applies; the others load when you work on matching files.
- Project skills live in `.claude/skills/`:
  - `add-dataset-policy`: onboard a new dataset (policy, cleaner, sample data, tests, docs)
  - `add-pii-detector`: add a regex detector with tests and spec updates
  - `release-milestone`: checks, docs and tag for a version such as v0.2
- Before you change `masking.py`, `keys.py` or `demask.py`, state which BRD requirement the change serves.
