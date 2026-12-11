---
name: add-dataset-policy
description: Onboard a new dataset (for example CFPB complaints) into Alias-DeId — classification policy, cleaner, synthetic sample, tests and docs. Use when asked to add, support or load a new data source.
---

# Add a dataset

Follow these steps in order. Do not skip the classification step: the policy is the privacy boundary.

1. **Find the real columns.** Ask the user for the header row of a downloaded file, or read the source's published data dictionary. Never copy real rows.
2. **Classify every column** in a new `src/alias_deid/policies/<dataset>.toml`:
   - `classification`: `public`, `internal`, `quasi_identifier`, `pii`, `special_category`
   - `action`: `keep`, `mask` (+ `domain`), `zip3`, `drop`, `scan_text` for free text
   - Set `dataset`, `record_id`, `dedupe_key`, `unknown_columns`, `required`
   - Reuse an existing domain only if the column must join to that domain (e.g. a borrower name that matches PPP `borrower_name`).
   - Write a `note` for every `pii`, `quasi_identifier` and `special_category` column explaining the choice.
3. **Write a cleaner** `clean_<dataset>_row(row, required)` in `src/alias_deid/clean.py` returning `(row, reasons)`. Reason codes: `missing:<col>`, `bad_format:<col>`, `out_of_range:<col>`. Register it in `CLEANERS` in `pipeline.py`.
4. **Add synthetic data** in `src/alias_deid/sample.py`: realistic shape plus the dataset's known problems (for CFPB: `XXXX` placeholders, `{$500.00}` amounts, typos, leaked phone numbers and account fragments in narratives). All values invented.
5. **Test** in `tests/test_<dataset>.py`:
   - end-to-end run reconciles (BR-13)
   - no injected identifier survives in masked output, logs or run report
   - dropped columns are absent; quarantine reasons are set
6. **Document**: add a section to `docs/pii-classification.md`, update the data model and traceability tables in `docs/technical-spec.md`, and the README data sources table.
7. Run `ruff check .`, `ruff format --check .`, `pytest -q`. All must pass.
