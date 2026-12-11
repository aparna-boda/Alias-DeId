---
name: add-pii-detector
description: Add or change a regex PII detector in Alias-DeId (for example IBAN, routing numbers, dates of birth) with tests and doc updates. Use when free-text detection misses an identifier type or over-masks.
---

# Add a PII detector

1. **Define the type.** Name it in upper case (e.g. `ROUTING`). Decide its priority against the existing ones in `detect.py` (`EMAIL 50, SSN 45, CARD 40, EIN 35, ACCOUNT 30, PHONE 20`). More specific patterns get higher priority.
2. **Write the pattern** in `_PATTERNS` in `src/alias_deid/detect.py`.
   - Anchor with `\b` or look-arounds so it does not match inside longer numbers.
   - Add a checksum where one exists (Luhn for cards, ABA checksum for routing numbers) to cut false positives.
   - If only part of the match is the identifier (e.g. digits after a keyword), return that group's span, as `ACCOUNT` does.
   - Make sure CFPB placeholders (`XXXX`, `XX/XX/XXXX`, `{$500.00}`) still do not match.
3. **Test** in `tests/test_detect.py`, all with invented values:
   - at least two positive examples in different formats
   - at least two negatives that look similar (wrong checksum, too short, inside a longer number)
   - an overlap case with an existing type, asserting which one wins
   - `scrub_text` output contains `[<TYPE>:al1.` and not the original
4. **Measure** (from v0.2): rerun the Gretel benchmark and record precision and recall for the new type. A drop in recall for names or addresses below 95% blocks the change.
5. **Document**: add a row to the regex table in `docs/technical-spec.md` (Detection design) and update the README feature list if user-visible.
6. Run `ruff check .`, `ruff format --check .`, `pytest -q`.
