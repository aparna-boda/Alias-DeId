---
paths:
  - "src/alias_deid/policies/**/*.toml"
  - "src/alias_deid/policy.py"
  - "docs/pii-classification.md"
---

# Policy and classification rules

- Every column gets a `classification` (`public`, `internal`, `quasi_identifier`, `pii`, `special_category`) and an `action` (`keep`, `mask`, `zip3`, `drop`, `scan_text`).
- `pii` and `special_category` can never be `keep`. Prefer `drop` for anything the analysis does not need (BR-14).
- Masked columns need a `domain`. Use the same domain only for columns that must join to each other.
- Quasi-identifiers (ZIP, amounts, jobs, industry) are re-identification risks in combination; note the reasoning in `note` and check decision C-02 in the technical spec.
- Keep `docs/pii-classification.md` in step with the TOML in the same change. If they disagree, the TOML is what runs, so fix the doc.
