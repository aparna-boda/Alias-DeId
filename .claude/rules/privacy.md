# Privacy rules

These apply to every change in this repository.

- Never create, copy or commit real personal data: no real PPP or CFPB rows in code, tests, docs, examples or commit messages. Use `alias_deid.sample` or invented values.
- Never print, log or write a key. Keys come only from `ALIAS_DEID_KEYS` / `ALIAS_DEID_ACTIVE_KEY` (or a KMS later).
- Never send raw or unmasked text to an external API, hosted model or web service, including for "quick checks".
- Never write an unmasked value to the demask audit log, run report or logs.
- Quarantine output contains raw values. Treat it like raw data: never print rows from it, only counts and reason codes.
- If a task would require breaking one of these rules, stop and ask instead.
