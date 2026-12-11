---
paths:
  - "src/alias_deid/masking.py"
  - "src/alias_deid/keys.py"
  - "src/alias_deid/demask.py"
---

# Masking, keys and demask rules

- The alias format `al1.<key id>.<base64url ciphertext>` is a public contract. Changing it, the normalisation in `normalize()`, or how the domain is passed as associated data changes every alias. Only do it under a new prefix (`al2`) with a migration path, and say so in the PR.
- Keep AES-SIV. Do not switch to a randomised cipher (Fernet, AES-GCM with random nonce): masked data must stay joinable (BR-05).
- New aliases always use the active key; old keys must stay usable for `unmask` (decision C-01).
- `unmask` must fail loudly (`AliasError`) on a wrong domain, unknown key id or tampered alias. Never return a partial or best-effort value.
- Demask: requester and approver must be different people; every request, denial and reveal writes one audit line; the revealed value is never written anywhere (BR-09 to BR-11).
- Any change here needs a test in `tests/test_masking.py` or `tests/test_demask.py`.
