# Technical spec — Alias-DeId

*Version 0.1 · 11 Dec 2026 · Aparna Kotakonda*

Alias-DeId turns raw PPP loan and CFPB complaint files into masked, joinable data for analysts. Each borrower gets a reversible alias, and only an approved reviewer can unmask it. This spec describes how the system meets the business requirements (BRD). Sections mark what is **built** (v0.1) and what is **planned**.

## Overview

| Item | Detail |
| --- | --- |
| Requirements | [BRD — Alias-DeId](brd.md) (IDs BR-xx, NFR-xx, C-xx, Q-xx below refer to it) |
| Current version | v0.1, single-machine reference pipeline, CI passing |
| Language | Python 3.11+ |
| Core libraries | `cryptography` (AES-SIV); `presidio-analyzer` optional |
| Planned scale-out | PySpark, Airflow, S3 (LocalStack locally), AWS EMR Serverless or GCP Dataproc Serverless |

**Design principles**

- **Allow-list, not block-list.** Only columns named in the policy reach the output.
- **Fail closed.** A row that cannot be cleaned goes to quarantine; a run that does not reconcile fails.
- **One masking function everywhere.** The single-machine and Spark versions call the same code, so their outputs can be compared.
- **Pseudonymisation, stated honestly.** Aliases can be reversed with the key, so masked output is still protected data.

## Architecture

Analysts see only aliases; raw data and keys stay inside the pipeline.

```mermaid
flowchart TB
    S[Public sources<br/>PPP loans, CFPB complaints] --> R[(Raw bucket<br/>deleted after 30 days)]
    subgraph P[Pipeline]
        C[Clean and validate] --> D[De-duplicate] --> A[Apply policy]
    end
    R --> C
    C --> Q[(Quarantine<br/>bad rows + reason codes)]
    P --> RR[Run report<br/>counts + reconciliation]
    K[Key ring - KMS<br/>AES-SIV keys, never on disk] -- encrypt --> A
    A --> M[(Masked output<br/>aliases only, Parquet)]
    M --> AN[Analysts - 15<br/>read masked data only]
    M -- alias --> DM[Demask service<br/>two-person approval]
    K -- decrypt --> DM
    FR[Fraud reviewers - 3<br/>one record, with a reason] -- request --> DM
    DM -- every step logged --> AL[(Audit log<br/>who, when, why; no values)]
```

Raw files enter one pipeline, which writes four outputs: masked data for analysts, a quarantine, a run report, and (through the demask service) an audit log. Keys live in a key service; only the pipeline and the demask service can use them.

| Runs on | Storage | Compute | Keys | Orchestration |
| --- | --- | --- | --- | --- |
| Local and CI (built) | Local folders; LocalStack S3 from v0.4 | Python | Environment variables | CLI; Airflow in Docker from v0.4 |
| AWS (planned v1.0) | S3 | EMR Serverless (Spark) | AWS KMS | Airflow (MWAA or self-hosted) |
| GCP (planned v1.0) | GCS | Dataproc Serverless (Spark) | Cloud KMS | Airflow (Cloud Composer or self-hosted) |

## Data model

Five datasets move through the system. Only the masked output is visible to analysts.

| Dataset | Format | Location | Who can read | Retention |
| --- | --- | --- | --- | --- |
| Raw input | CSV (PPP: ~11M rows across files; CFPB: one large CSV) | `raw/` bucket | Pipeline only | 30 days (NFR-03) |
| Masked output | CSV in v0.1; Parquet from v0.3, partitioned by dataset and run date | `masked/` bucket | Analysts, fraud reviewers | Agreed audit period (Q-05) |
| Quarantine | CSV: original columns + `_file` + `_reasons` | `quarantine/` bucket | Data stewards only (holds raw values) | 30 days, like raw |
| Run report | JSON, one per run | `reports/` | Data team, auditors | Audit period |
| Demask audit log | Append-only JSON Lines | `audit/` (write-once storage in cloud) | Compliance, auditors | Audit period |

**CFPB complaints** use the same five datasets; the masked output keeps categories, company, state, dates and responses, masks the complaint ID, cuts ZIP to 3 digits, drops Tags, and scrubs the narrative.

**Masked output columns (PPP):** the policy's `keep`, `mask` and `zip3` columns in input order. Masked columns hold aliases such as `al1.k2026.vQHKcSH3...`; ZIP codes look like `021XX`. Special-category columns are absent.

**Run report fields:** `dataset`, `key_id`, `files`, `rows_in`, `rows_out`, `rows_quarantined`, `duplicates_removed`, `quarantine_reasons` (count per reason code), `masked_values` (count per column), `text_detections` (count per PII type), `columns_dropped`, `unknown_columns`, `reconciled`, `seconds`.

**Audit log fields:** `ts`, `request_id`, `requester`, `approver`, `record_alias`, `field`, `reason`, `outcome`. The revealed value is never written.

**Quarantine reason codes:** `missing:<column>`, `bad_format:<column>`, `out_of_range:<column>`, `bad_format:extra_fields`. Codes hold no data values, so they are safe to log.

## Masking design

Masking uses AES-SIV (RFC 5297), a deterministic authenticated cipher. The same value in the same domain always gives the same alias, and only the key holder can reverse it. **Built.**

**Alias format**

```
al1.<key id>.<base64url ciphertext>
```

- `al1`: format version, so the format can change later without ambiguity
- `<key id>`: which key made it, for rotation (letters and digits only)
- ciphertext: AES-SIV output (16-byte authentication tag + encrypted value), URL-safe base64, no padding

**Domains.** Each masked column names a domain (`borrower_name`, `street_address`, `loan_number`). The domain is passed as associated data, so:

- columns in the same domain share aliases and can be joined;
- the same text in two domains gets two different aliases;
- an alias cannot be unmasked under the wrong domain.

Free-text spans use domains per PII type, such as `text_email` and `text_phone`.

**Normalisation before masking.** Values are trimmed, internal spaces collapsed and upper-cased, so `"  maria   alvarez "` and `"MARIA ALVAREZ"` get one alias. Unmasking returns the normalised value. Empty values stay empty.

**Key management**

| Item | Design |
| --- | --- |
| Key size | 64 bytes (AES-256-SIV) |
| Local and CI | `ALIAS_DEID_KEYS="id:base64,..."` and `ALIAS_DEID_ACTIVE_KEY` environment variables; `alias-deid keygen` creates one |
| Cloud (planned) | Keys stored in AWS KMS or GCP Cloud KMS, unwrapped at job start, never written to disk or logs |
| Rotation | New aliases always use the active key. Older keys stay in the key ring for unmasking only. See decision C-01. |
| Tamper check | A changed alias fails authentication and is rejected, never decrypted to junk |

## Detection design

Free text is scanned in two layers, and every detected span is replaced with `[KIND:alias]`. Regex is **built**; NER is **planned for v0.2**.

**Layer 1: regex rules**

| Kind | Rule | Priority |
| --- | --- | --- |
| EMAIL | Standard address pattern | 50 |
| SSN | `NNN-NN-NNNN`, excluding invalid ranges (000, 666, 9xx) | 45 |
| CARD | 13–19 digits with optional spaces or dashes, **and** a valid Luhn checksum | 40 |
| EIN | `NN-NNNNNNN` | 35 |
| ADDRESS | House number + at least one name word + street type (Street, Ave, Rd, Lane, ...), optional direction and unit, plus a following city/state/ZIP or UK postcode; PO boxes; continental forms (Hauptstraße 12, Rue de Rivoli 45) | 32 |
| ACCOUNT | 4–17 digits after a keyword: account, acct, a/c, loan, with optional "number", "no.", "#" or "ending in" | 30 |
| PHONE | US formats, with optional +1, brackets, dots or dashes | 20 |

**Layer 2: named entities (in progress).** Microsoft Presidio running locally (spaCy model `en_core_web_lg` by default, set by `ALIAS_DEID_SPACY_MODEL`) finds PERSON, LOCATION, US_BANK_NUMBER, US_DRIVER_LICENSE and IBAN_CODE, kept above a score threshold of 0.5 (to be tuned on the benchmark). No text leaves the environment, as the BRD requires. A self-hosted LLM pass is an option only if the benchmark shows Presidio misses too much.

**Layer 1b: names by cue word (built).** A PERSON pattern finds names after cue words in letters and forms (Dear, Attn:, Borrower:, Signed by, Sincerely, ...), skipping generic phrases such as "Dear Customer" or "From: Acme Bank". Person spans from any detector are widened to a leading title (Mr., Dr.), a preceding first name, following initials or surname, and suffixes (Jr., III), so "Mr. John A. Smith Jr." is masked whole.

**Layer 1b+: known given names (built).** A PERSON pattern for a common given name followed by one or two name words ("Leah Kim", "PRIYA NGUYEN"), checked against a bundled list (`lexicons/first_names.txt`) spanning several naming traditions. Given names that are also common English words (May, Grace, Will, Chase) are left out, and a street type or state code after the name rejects the match. It ranks below NER, so a model's span wins when both fire.

**Layer 1c: structure-aware detection (built, `structured.py`).** In structured text the structure says what a value is: CSV columns by header ("customer_name", "billing_address"), XML tags and JSON keys by name, `Label: value` lines, X12 EDI N1/NM1 (names) and N3 (street) segments, and SWIFT :50:/:59: party fields. Field names for companies, banks, products, IDs and user names are excluded. Structured addresses outrank the ADDRESS regex, because the field marks out the whole address.

**Layer 2b: trained model (built, `train.py`).** A small spaCy NER model trained on the Gretel *train* split for exactly two labels: PERSON (name, first_name, last_name) and ADDRESS (street_address). English documents only; template placeholders are skipped; spans are trimmed of edge whitespace and punctuation; a dev set is carved from the train split. The model is a CPU "efficiency" CNN without word vectors, so it trains on a standard CI runner and stays small. It is scored only on the *test* split, which training never sees. Run with `alias-deid train-ner` or the Train NER workflow; the detector loads it from `ALIAS_DEID_NER_MODEL` and ranks just above Presidio.

**Overlap resolution.** When spans overlap, the higher-priority one wins, then the longer one. Regex spans outrank NER spans, because structured matches are more precise.

**CFPB placeholders.** CFPB's own `XXXX` and `XX/XX/XXXX` masks and `{$500.00}` amounts are not matched, so they are not counted as detections.

**Known limits.** The ACCOUNT rule can over-mask (for example a year after the word "loan"); the BRD accepts over-masking. Regex alone does not find names. Presidio has no street-address recogniser, so street addresses have their own regex (ADDRESS). It requires a name word before the street type, so phrases like "3 Way split" do not match; it can still over-mask names such as "200 Data Center".

## Pipeline stages

Each row passes through six stages in order. Every row ends in exactly one of three places: masked output, quarantine, or the duplicate count. **Built** for PPP.

1. **Read.** CSV files are streamed row by row (`utf-8-sig`, so a byte-order mark is ignored). Each file's header is checked against the policy.
    - Unknown columns are dropped (`unknown_columns = "drop"`) or stop the run (`"fail"`).
    - All files in one run must produce the same output columns, or the run stops.
    - A row with more values than the header goes to quarantine as `bad_format:extra_fields`.
2. **Clean and validate** (per dataset; PPP rules below, CFPB rules after them).
    - Required fields present: LoanNumber, BorrowerName, BorrowerState, InitialApprovalAmount, ServicingLenderName.
    - LoanNumber digits only; state two letters, upper-cased.
    - ZIP: 3–5 digits or ZIP+4, padded back to 5 digits (spreadsheets drop leading zeros).
    - Amounts: `$` and commas removed, must be a number and not negative, stored with 2 decimals.
    - Dates: `MM/DD/YYYY` or `YYYY-MM-DD`, stored as ISO dates.
    - JobsReported: whole number. Borrower name spaces collapsed.
    - CFPB: Complaint ID digits only; dates `MM/DD/YYYY`, `MM/DD/YY` or ISO, stored as ISO; state two letters; ZIP accepted as 5 digits, 3 digits + `XX`, or blank (the CFPB publishes all three).
3. **Quarantine.** Any failed check sends the row, with all its reason codes, to the quarantine file. It never reaches analysts.
4. **De-duplicate.** The first row for each `LoanNumber` is kept; later copies are counted as duplicates. v0.1 holds seen keys in memory; the Spark version uses a distributed `dropDuplicates`.
5. **Apply policy.** Per column: `keep`, `mask` (alias in its domain), `zip3` (`02134` → `021XX`), `drop` (column removed), or `scan_text` (detection, then span masking).
6. **Reconcile and report.** The run checks rows in = rows out + rows quarantined + duplicates removed. A mismatch fails the run. The run report is written either way.

## Demask service

A fraud reviewer can recover one original value after a second person approves. Every step is written to the audit log. **Built** as a Python API; a web or CLI front end is planned.

1. **Request.** A reviewer names the record's alias, the field, its domain and a reason. The service gives back a request id.
2. **Approve and reveal.** A different person approves the request. The service unmasks the value, returns it once, and closes the request.

| Check | Result if it fails | Audit outcome |
| --- | --- | --- |
| Requester is an authorised reviewer | Refused | `denied_not_reviewer` |
| A reason is given | Refused | `denied_no_reason` |
| Approver is not the requester | Refused | `denied_self_approval` |
| Approver is authorised | Refused | `denied_not_approver` |
| Request exists and has not been used | Refused | none (unknown request) |
| All checks pass | Value revealed | `requested`, then `revealed` |

**Planned:** reviewer and approver lists read from the identity provider instead of code; pending requests stored durably instead of in memory; a time limit on pending requests.

## Decisions on BRD conflicts

Each decision below is a proposal until the client signs it off.

| ID | Conflict | Proposed decision | How the design supports it |
| --- | --- | --- | --- |
| C-01 | Yearly key rotation changes every alias and breaks joins across years | Keep old keys in the key ring for unmasking only. After rotation, re-mask history in a background job, so all current data shares one key. | Every alias carries its key id; the key ring unmasks any listed key. Tested in `test_key_rotation_old_aliases_still_unmask`. |
| C-02 | ZIP + industry + amount + jobs can identify a sole trader | Keep 3-digit ZIP (built). Add amount and jobs banding and small-group suppression (fewer than 10) to aggregate outputs (planned v0.5). | `zip3` action in the policy; banding and suppression as new policy actions. |
| C-03 | Raw files deleted at 30 days, but auditors need proof of processing | Delete raw files at 30 days. Keep run reports, the audit log and a SHA-256 checksum of each input file for the audit period. | Run report already holds counts and file names; checksums added in v0.4. |

## Security and logging

**Access by role**

| Role | Raw | Quarantine | Masked | Keys | Audit log |
| --- | --- | --- | --- | --- | --- |
| Pipeline service account | Read | Write | Write | Use (encrypt) | Write |
| Analysts | No | No | Read | No | No |
| Fraud reviewers | No | No | Read | Through demask service only | No |
| Data stewards | No | Read | Read | No | No |
| Compliance and auditors | No | No | No | No | Read |

**Logging (NFR-04).** Logs are JSON lines. Only fields on an allow-list are written (counts, file names, reason codes, key id, request ids, user names); any other field is replaced with `<redacted>`. An end-to-end test checks that no borrower name appears in the logs. **Built.**

**Other controls**

- No raw data sent to external APIs; NER runs locally (BRD constraint).
- Keys never in the repository; `.gitignore` blocks keys and data files.
- Tests and CI use synthetic data only.
- Cloud storage encrypted at rest; audit log on write-once storage (planned v1.0).

## Testing and accuracy plan

Correctness is tested on every push; accuracy is measured against labelled data. v0.1 has 26 tests, all passing in CI on Python 3.11–3.13.

| Level | What it checks | Data | Status |
| --- | --- | --- | --- |
| Unit | Masking round trip, determinism, domains, tampering, key rotation; each regex rule; Luhn; cleaning rules; policy validation | Fixed strings | Built |
| End-to-end | Full run: reconciliation, no raw names or addresses in output or logs, joins across files, quarantine reasons, dropped columns | Synthetic PPP-shaped files with injected mess | Built |
| CLI smoke | keygen, sample, run on 2,000 synthetic rows | Synthetic | Built (CI) |
| Accuracy benchmark | Precision and recall per PII type; **pass bar: recall ≥ 95% for names and addresses** (BR-08) | Gretel synthetic finance PII (55,940 labelled documents, Apache 2.0), English test split | Built: `alias-deid bench`, Benchmark workflow |
| Real-data check | Recall on hand-labelled samples, reviewed by a person | ~300 PPP rows, ~200 CFPB narratives | Planned v0.2 |
| Parity | Spark output equals reference pipeline output on the same sample, byte for byte | Synthetic + PPP sample | Planned v0.3 |
| Scale | Run time and cost for the full ~11M PPP rows | Real PPP | Planned v0.3 |

Only aggregate metrics are published. Hand-labelled real samples stay out of the repository.

**How the benchmark scores (built).** Scoring is label-agnostic, because what matters for privacy is whether personal data was masked, not which label the detector gave it.

- A labelled span counts as **caught** when at least 80% of its characters fall inside predicted spans (`--coverage` changes this).
- **Recall** is reported per Gretel label; the BR-08 gate groups `name`, `first_name` and `last_name` as *names*, and `street_address` on its own.
- **Gate scope (decision D-01):** the gate is computed on prose documents only. Machine-readable formats (CSV, EDI, FpML, FIX Protocol, SWIFT Message, MT940, BAI Format, XBRL) and all types together are reported beside it. Any other document type counts as prose.
- **Precision** is the share of predicted spans that overlap any labelled span. Gretel also labels some non-personal values (company, date, time), so precision is measured against all labels.
- The benchmark runs in the Benchmark workflow on GitHub Actions, which downloads the test split at run time; reports contain counts only, never document text.
- Run with `--enforce-gate` to fail when BR-08 is not met. The gate is not enforced in CI until v0.2 is complete.

**Results so far (11 Dec 2026).** Gretel test split, 2,962 English documents. No configuration meets BR-08 yet.

| Configuration | Names recall | Street-address recall | Overall recall | Precision |
| --- | ---: | ---: | ---: | ---: |
| Regex only | 0.8% | 0.0% | 6.6% | 85.3% |
| Regex + Presidio (`en_core_web_lg`) | 68.8% | 4.4% | 23.9% | 66.1% |
| + ADDRESS regex, USPS suffixes (regex only) | 1.4% | 73.9% | 15.4% | 80.7% |
| + ADDRESS regex, USPS suffixes (regex + Presidio) | 68.7% | 81.5% | 32.9% | 66.1% |
| + spaCy transformer model instead of lg (same code as row above) | 70.9% | 80.8% | 33.0% | 73.2% |
| + cue-word names, name widening (regex + Presidio lg) | 71.7% | 81.5% | 33.8% | 65.4% |
| + structure-aware detector (regex + Presidio lg) | 79.7% | 86.8% | 37.6% | 63.6% |
| + middle-initial names, FIX names, EDI contacts (regex + Presidio lg) | 81.3% | 86.9% | 38.0% | 63.6% |

From here the BR-08 gate is measured on prose documents only (decision D-01), and template placeholders such as `[Party Name]` are excluded from scoring (228 in the test split).

| Configuration (prose documents, BR-08 gate) | Names recall | Street-address recall | Precision (all docs) |
| --- | ---: | ---: | ---: |
| Same detectors as the row above | 83.1% | 87.9% | 63.6% |
| + given-name list, placeholders excluded (regex only) | 56.1% | 83.1% | 79.3% |
| + given-name list, placeholders excluded (regex + Presidio lg) | **84.9%** | **90.2%** | 63.8% |

Structured formats with the same detectors: names 76.8%, street addresses 82.6%.

**Trained model (12 Dec 2026).** First run: 20,000 English train documents (18,000 train, 2,000 dev; 29,472 person and 14,299 address spans), stopped early by patience after about 13,000 steps; dev F-score about 84%.

| Configuration (prose documents, BR-08 gate) | Names recall | Street-address recall | Precision (all docs) |
| --- | ---: | ---: | ---: |
| Regex + trained model | 86.5% | 88.3% | 81.5% |
| Regex + Presidio lg + trained model | **89.5%** | **94.4%** | 64.2% |

The trained model alone beats Presidio on names and is far more precise; combined, addresses are 0.6 points from the gate.

A second run on the same 20,000 documents with more patience (6,000 steps, into a second epoch, dev F about 85%) scored names 89.7% and addresses 94.0% (regex + Presidio + trained), within noise of the first: the model has plateaued at this data size. An empty workflow input had silently fallen back to the 20,000 default; `0` now means all documents explicitly.

A third run on all 25,948 English train documents (23,354 train, 2,594 dev; 38,487 person and 18,621 address spans; dev F about 87%) is the best so far, but by little:

| Training run (prose documents, BR-08 gate) | Names, regex + trained | Names, + Presidio | Addresses, regex + trained | Addresses, + Presidio |
| --- | ---: | ---: | ---: | ---: |
| 1: 20,000 docs | 86.5% | 89.5% | 88.3% | 94.4% |
| 2: same 20,000, patience 6,000 | 86.6% | 89.7% | 87.9% | 94.0% |
| 3: all 25,948 docs | 87.7% | **89.9%** | 88.8% | **94.7%** |

More data and longer training add about half a point. Addresses are 0.3 points from the gate; names are about 5 points short. The next levers are model capacity (static word vectors, or a transformer encoder) rather than more of the same training. Structured formats with all three: names 84.2%, addresses 85.8%.

What the baseline shows:

- Regex does its job on structured identifiers: email 97.4%, SSN 90.8%. Phone (65.8%) and card numbers (47.4%) miss international and unusual formats.
- Presidio lifts names from 0.8% to 68.8%, but single last names (31.5%) are often missed.
- Street addresses were the biggest gap: 4.4% even with Presidio, which has no street-address recogniser. An ADDRESS regex with the full USPS suffix list brought this to 81.5%. The remaining misses are a long tail of formats, plus template leftovers in the synthetic text such as `[Street Address]`, which no detector should be expected to catch.
- The transformer model (`en_core_web_trf`) raised precision (73.2%) but barely moved name recall, at about 8× the run time, so lg stays the default.
- Recall by document type showed the real split: names at 85–92% in prose (emails, loan applications, support logs) but 24–59% in structured formats (CSV, EDI, FpML, FIX, SWIFT), where NER has no sentence context. The structure-aware detector lifted CSV names to 84% and FpML names to 86%.
- On seven prose document types (email, loan and credit applications, support logs, payment confirmations, claim forms, financial aid applications; 443 documents), recall is 91.5% for names and 94.0% for street addresses.
- Format-specific rules then lifted names in FIX from 53% to 63%, EDI 38% to 54%, MT940 53% to 58% and SWIFT 62% to 64%. ISDA definitions stay at about 50%.
- Decision D-01 (12 Dec 2026): the gate covers prose and narrative documents; structured formats are reported separately.
- Prose types below the gate pull the number down most: ISDA definitions (about 50%, many legal role phrases labelled as names), employment contracts (68%), policyholder reports (78%) and bills of lading (79%).
- Rule-based gains are now 1–2 points per change. The next large step is likely a model trained on the dataset's own train split (spaCy NER fine-tuned on 50,776 labelled documents, evaluated on the untouched test split).
- Many Gretel labels (dates, company, IDs, routing numbers, IP addresses) are outside BR-08; whether each must be masked is a policy question for the client.

## Operations

The pipeline runs monthly and must finish before the 5th (NFR-01). Scheduling and monitoring are **planned for v0.4**.

| Area | Design |
| --- | --- |
| Schedule | Airflow DAG on the 1st of each month: download → checksum → run → publish → delete raw files older than 30 days |
| Retries | Download and cloud steps retry 3 times with back-off; the masking run does not retry on a reconciliation failure |
| Failure alerts | Failed run, reconciliation mismatch, or quarantine above a threshold (proposed: 5% of rows) alerts the data team |
| Monitoring | Run report trend: rows in, quarantine rate per reason, detections per PII type, run time |
| Schema change | An unknown column is dropped and listed in the run report; in strict mode the run stops for review |
| Re-runs | Safe to re-run: the same input and key produce the same output |

## Requirements traceability

| BRD ID | Component | Test | Status |
| --- | --- | --- | --- |
| BR-01 | Policy `mask` on BorrowerName, BorrowerAddress | `test_end_to_end` | Built |
| BR-02 | Policy classifies BorrowerName as `pii` | `test_end_to_end` | Built |
| BR-03 | `zip3` action; suppression planned | `test_end_to_end` | Partly built |
| BR-04 | Policy `keep` on lender columns | `test_end_to_end` | Built |
| BR-05 | AES-SIV + domains + normalisation | `test_same_value_same_alias`, `test_end_to_end` | Built |
| BR-06 | CFPB policy: narrative `scan_text` with regex, structure, trained NER (optional Presidio) | `test_cfpb.py`, `test_detect.py` | Built |
| BR-07 | Regex rules; LoanNumber masked | `test_detect.py` | Built |
| BR-08 | `bench.py` gate; detectors in `detect.py`, `structured.py` | `test_bench.py`, `test_detect.py`, `test_structured.py` | Names 79.7%, addresses 86.8%; gate not yet met |
| BR-09 | `DemaskService` | `test_two_person_reveal` | Built |
| BR-10 | Self-approval and approver checks | `test_self_approval_denied` | Built |
| BR-11 | Audit log | `test_demask.py` | Built |
| BR-12 | Quarantine with reason codes | `test_end_to_end` | Built |
| BR-13 | Reconciliation | `test_end_to_end` | Built |
| BR-14 | Policy `drop` | `test_end_to_end` | Built |
| BR-15 | Small-group suppression | — | Planned v0.5 |
| NFR-04 | Allow-list logger | `test_logs_redact_unlisted_fields` | Built |
| NFR-05, NFR-06 | Key ring with key ids | `test_key_rotation_old_aliases_still_unmask` | Built locally; KMS planned |

## Milestones

v0.2 must meet the 95% recall gate before the pipeline is scaled up, so the Spark work never scales a detector that misses too much. Dates are not set yet.

| Version | Scope | Status |
| --- | --- | --- |
| v0.1 · Reference pipeline | Policy, AES-SIV masking, regex detection, demask with audit log | Built; CI passing |
| v0.2 · Accuracy | CFPB loader, Presidio NER, Gretel benchmark per PII type; gate: recall 95% or more | Next |
| v0.3 · Scale with Spark | Spark job on ~11M PPP rows, Parquet output, parity with reference pipeline | Planned |
| v0.4 · Orchestration | Airflow DAG, LocalStack S3, input checksums (C-03), alerts on failure | Planned |
| v0.5 · Re-identification | Amount and jobs banding, small-group suppression (closes C-02) | Planned |
| v1.0 · Cloud deploy | Terraform for AWS and GCP, KMS keys, write-once audit, serverless Spark | Planned |
