# Alias-DeId

**Joinable, reversible de-identification for messy financial data.**

Every borrower gets an alias: the same alias in every file, so analysts can still count, join and de-duplicate, and only an approved reviewer can look behind it.

[![CI](https://github.com/aparna-boda/alias-deid/actions/workflows/ci.yml/badge.svg)](https://github.com/aparna-boda/alias-deid/actions/workflows/ci.yml)

**Docs:** [Business requirements (BRD)](docs/brd.md) · [Technical spec](docs/technical-spec.md) · [PII classification matrix](docs/pii-classification.md) · [Agent instructions](AGENTS.md)

> Status: **v0.1** — single-machine reference pipeline, tested on synthetic PPP-shaped data. Spark, Airflow and S3 come next (see [Roadmap](#roadmap)).

## The problem

A lending-analytics team wants to study which lenders and loan types attract the most consumer complaints, using two public US datasets: **SBA PPP loan records** (about 11 million rows) and **CFPB consumer complaints**. Both contain personal data:

- Many PPP borrowers are sole proprietors, so the "business name" is a person's name.
- Complaint narratives still leak names and account fragments after CFPB's own scrubbing.
- The files are messy: inconsistent casing, ZIP codes that lost their leading zeros, duplicates across files, missing and malformed fields.

Plain hashing breaks reversibility; random tokens break joins; deleting columns breaks the analysis. Alias-DeId keeps the data useful without exposing anyone.

## What it does

```mermaid
flowchart LR
    A[Raw CSV files] --> B[Clean & validate]
    B -- bad rows + reason codes --> Q[(Quarantine)]
    B --> C[De-duplicate]
    C --> D[Apply policy]
    D -- keep / zip3 / drop --> E[(Masked output)]
    D -- mask: AES-SIV alias --> E
    D -- scan_text: regex + NER --> E
    E --> R[Run report + reconciliation]
    E -. alias .-> X[Demask service]
    X -- two-person approval --> Y[Original value]
    X --> L[(Audit log)]
```

| Step | Detail |
| --- | --- |
| **Policy-driven** | A TOML policy classifies every column (`public`, `internal`, `quasi_identifier`, `pii`, `special_category`) and assigns an action. It is an allow-list: unknown columns are dropped or stop the run. See the [PII classification matrix](docs/pii-classification.md). |
| **Clean & quarantine** | Standardises dates, amounts, states and ZIP codes (restoring lost leading zeros). Bad rows go to quarantine with reason codes such as `missing:BorrowerName`, never to analysts. |
| **Deterministic masking** | AES-SIV encryption, bound to a domain (`borrower_name`, `street_address`, ...). Same input, same alias; tampered aliases fail to decrypt. |
| **Free-text scrubbing** | Names (cue words, document structure such as CSV headers, XML tags, EDI and SWIFT fields, plus optional Presidio NER), emails, phone numbers, street addresses, SSNs, EINs, Luhn-checked card numbers and account numbers are replaced with `[KIND:alias]`. CFPB's `XXXX` placeholders are left alone. Optional Microsoft Presidio adds names and locations, running locally. |
| **Controlled unmasking** | One record at a time, with a reason, approved by a second person. Every request, approval and denial is written to an audit log that never stores the revealed value. |
| **Reconciliation** | Every run proves `rows in = rows out + rows quarantined + duplicates removed`, or fails. |
| **PII-free logs** | Structured JSON logs with an allow-list of fields; anything else is written as `<redacted>`. |
| **Key rotation** | Aliases carry a key id. New aliases use the active key; old keys stay available for unmasking. |

## Quick start

```bash
pip install -e ".[dev]"

# 1. Create a key (prints shell exports; never commit it)
eval "$(alias-deid keygen --key-id k2026)"

# 2. Generate synthetic PPP-shaped data with real-world mess (or --dataset cfpb)
alias-deid sample --rows 5000 --out data/sample

# 3. Run the pipeline
alias-deid run data/sample/*.csv --out output

# 3b. CFPB complaints: narratives are scanned for identifiers the CFPB's scrubbing missed
alias-deid sample --dataset cfpb --rows 2000 --out data/cfpb
alias-deid run data/cfpb/*.csv --policy cfpb --out output/cfpb

# 4. Scrub free text
echo "Call me at 555-201-7788, acct ending in 4417" | alias-deid scrub

# 5. Measure detection accuracy on the Gretel labelled set (needs internet)
pip install -e ".[bench,ner]" && python -m spacy download en_core_web_lg
alias-deid bench --download --detectors regex,presidio
```

Example run on 5,000 synthetic loans split across two overlapping files:

```json
{
  "rows_in": 5250,
  "rows_out": 4750,
  "rows_quarantined": 260,
  "duplicates_removed": 240,
  "reconciled": true
}
```

Output (`output/masked/ppp.csv`):

```
LoanNumber,DateApproved,BorrowerName,BorrowerAddress,BorrowerCity,BorrowerState,BorrowerZip,...,ServicingLenderName
al1.k2026.9tR92B...,2020-05-12,al1.k2026.vQHKcS...,al1.k2026.Od6enU...,Boston,MA,021XX,...,Harbor Community Credit Union
```

## Design decisions

**Why AES-SIV and not hashing, Fernet or random tokens?**

| Approach | Joinable | Reversible | Note |
| --- | --- | --- | --- |
| Random tokens | No | Only with a lookup table | The table is itself a sensitive dataset |
| SHA-256 / HMAC | Yes | No | Fraud review needs the original back |
| Fernet | No | Yes | Random IV: the same name encrypts differently every time |
| **AES-SIV** | **Yes** | **Yes** | Deterministic authenticated encryption (RFC 5297) |

**Pseudonymisation, not anonymisation.** Aliases can be reversed with the key, so the masked output is still personal data in law and must be protected accordingly. The project is named for that honestly.

**Re-identification.** Masking names is not enough: ZIP code + industry + loan amount + jobs reported can single out a sole trader. ZIP codes are cut to 3 digits; banding amounts and suppressing small groups are on the roadmap.

## Requirements traceability

Requirements come from the [business requirements document](docs/brd.md) written for a fictional client, Ledgerline.

| ID | Requirement | Status |
| --- | --- | --- |
| BR-01 | Analysts see only masked names and street addresses | Done, tested |
| BR-02 | Sole proprietors' business names treated as personal data | Done |
| BR-03 | Location kept, with re-identification controls | ZIP3 done; small-group suppression planned |
| BR-04 | Lender names stay readable | Done |
| BR-05 | Same borrower, same alias across files | Done, tested |
| BR-06 | Complaint narratives scanned for missed identifiers | Done: CFPB policy + narrative scan, tested |
| BR-07 | Financial identifiers detected and masked | Done for loan numbers, SSN, EIN, cards, accounts, phone, email |
| BR-08 | At least 95% recall on names and addresses | Prose documents (gate, D-01): names 89.5%, street addresses 94.4% with the trained model; target 95% ([details](docs/technical-spec.md#testing-and-accuracy-plan)) |
| BR-09 – BR-11 | Two-person demask with audit log | Done, tested (Python API) |
| BR-12 | Quarantine for bad records | Done, tested |
| BR-13 | Reconciliation on every run | Done, tested |
| BR-14 | Drop columns analysts do not need | Done (special-category fields) |
| NFR-04 | No personal data in logs | Done, tested |

## Roadmap

- [x] **v0.1** Reference pipeline, policy, AES-SIV masking, regex detection, demask with audit, reconciliation, CI
- [ ] **v0.2** ~~Accuracy benchmark~~ (done) · ~~street-address detector~~ · ~~structure-aware detection (CSV, XML, JSON, EDI, SWIFT)~~ · ~~trained NER model~~ (names 89.5%, addresses 94.4%) · ~~CFPB loader~~ · prose names → 95% · prose addresses → 95% · CFPB loader
- [ ] **v0.3** Spark job applying the same policy at 11M-row scale; Parquet output; results checked against the reference pipeline
- [ ] **v0.4** Docker Compose with LocalStack S3 and Airflow DAG; quarantine and masked buckets
- [ ] **v0.5** Re-identification controls: amount banding, small-group suppression
- [ ] **v1.0** Optional Terraform for AWS (EMR Serverless + S3 + KMS) and GCP (Dataproc Serverless + GCS + Cloud KMS)

## Data sources

| Dataset | Use | Licence |
| --- | --- | --- |
| [SBA PPP FOIA data](https://data.sba.gov/dataset/ppp-foia) | Main raw input | Public domain |
| [CFPB Consumer Complaint Database](https://www.consumerfinance.gov/data-research/consumer-complaints/) | Free-text input | US government public data |
| [Gretel synthetic PII finance](https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual) | Labelled accuracy benchmark | Apache 2.0 |

## Responsible-data rules

- Raw, masked, quarantined and demasked data are never committed; `.gitignore` blocks data files and keys.
- Data is downloaded at run time. Published results are aggregates only.
- PPP names and addresses are treated as personal data even though the government published them.
- Tests and CI use synthetic data only.

## Credits

Builds on the *Data-DeID-Pipeline* design co-written with [Sambhavi](https://github.com/sivasambhavi/Data-DeID-Pipeline) for healthcare data, rebuilt here for the finance domain with joinable masking, reconciliation and controlled unmasking.

## Licence

MIT
