# BRD — Alias-DeId: finance PII de-identification pipeline

*Version 0.1 draft · 11 Dec 2026 · Aparna Kotakonda*

> Portfolio project. Ledgerline and its staff are a fictional client, used to practise requirements gathering the way a consulting engagement would run it.

Ledgerline needs Alias-DeId, a pipeline that turns raw PPP loan and CFPB complaint data into masked, joinable data for 15 analysts, with controlled unmasking for 3 fraud reviewers. This BRD records what the business needs; the [technical spec](technical-spec.md) describes how the system meets it.

## Document control

| Item | Detail |
| --- | --- |
| Client | Ledgerline (fictional fintech, Bengaluru) |
| Client owner | Meera Iyer, Head of Data Privacy & Compliance |
| Prepared by | Aparna Kotakonda, consultant |
| Version | 0.1 draft |
| Status | Awaiting client review |
| Source | Requirements interview with Meera Iyer |

## Background and business goal

Ledgerline's US bank partners want a monthly report showing which lenders and loan types attract the most consumer complaints, so they can price risk better. The analytics team will build it from two public US datasets: SBA PPP loan records and CFPB consumer complaints.

Both datasets contain personal information. Many PPP borrowers are sole proprietors, so the business name is often a person's name. Complaint narratives can still hold names and account fragments after CFPB's own scrubbing. Legal will not let analysts work on the raw files.

**Goal:** analysts produce the monthly lender-risk report from de-identified data only, and no personal data is exposed in the process.

## Scope

**In scope**

- SBA PPP loan records (about 11 million rows, multi-file CSV)
- CFPB consumer complaints, including free-text narratives
- Cleaning, PII detection, masking, quarantine of bad records
- Controlled unmasking for the fraud-review team, with approval and audit log
- Monthly scheduled runs and run reports

**Out of scope**

- Real-time or streaming processing
- Building the lender-risk report or dashboards themselves
- Other data sources (to be raised as change requests)
- Hosting or production operations after handover, unless agreed separately

## Stakeholders and users

| Who | Role | Data access | Interest |
| --- | --- | --- | --- |
| Meera Iyer | Head of Data Privacy & Compliance; requirements owner | Approves unmasking requests | No personal data exposed; audit-ready evidence |
| CTO | Co-approver of requirements | None needed | Fits existing stack, budget and timeline |
| Analytics team (15) | Build the lender-risk report | Masked data only | Clean, joinable data by the 5th of each month |
| Fraud-review team (3) | Investigate suspicious borrowers | Masked data; unmask single records with approval | Fast, controlled access to real names |
| Bank partners | Receive the report | Aggregate results only | Reliable risk insight; vendor meets their security terms |
| Auditors | Review compliance | Audit logs and run reports | Proof of who saw what, and that no records were lost |

## Business requirements

Priority uses MoSCoW: Must, Should, Could. Each requirement has an acceptance test that proves it is met.

| ID | Requirement | Acceptance criterion | Priority |
| --- | --- | --- | --- |
| BR-01 | Analysts see only masked borrower names and street addresses. | A sample of analyst-facing output contains no raw names or street addresses. | Must |
| BR-02 | All borrower names are treated as personal data, including business names of sole proprietors. | The PII classification matrix marks borrower name as PII; every borrower name is masked. | Must |
| BR-03 | City, state and ZIP code stay readable, subject to the re-identification check (C-02). | Fields present in output; C-02 resolved before sign-off. | Must |
| BR-04 | Lender names stay readable so lenders can be compared. | Lender name unchanged in output. | Must |
| BR-05 | The same borrower always gets the same masked value, so records can be counted once across files. | Masking the same input twice gives the same output; duplicate borrowers join correctly. | Must |
| BR-06 | Complaint narratives are scanned for names, account numbers and other identifiers that CFPB's scrubbing missed. | Detected identifiers in narratives are masked; results measured under BR-08. | Must |
| BR-07 | Financial identifiers are detected and masked: loan numbers if classed sensitive, account fragments, tax IDs, phone numbers, emails. | Each type is listed in the classification matrix and tested. | Must |
| BR-08 | Detection catches at least 95% of personal names and addresses in prose and narrative text (complaint narratives, letters, forms, contracts). Over-masking is acceptable. | Recall of at least 95% on the prose documents of a labelled test set; machine-readable formats (CSV, EDI, FpML, FIX, SWIFT, MT940, BAI, XBRL) reported separately (decision D-01). | Must |
| BR-09 | Fraud reviewers can unmask a single record. | An authorised reviewer can see the original value for an approved request. | Must |
| BR-10 | Each unmasking request needs approval from a second person. | A request without a second approval is refused. | Must |
| BR-11 | Every unmasking is logged: who asked, who approved, which record, when. | Audit log entry exists for 100% of unmasking events. | Must |
| BR-12 | Records that fail cleaning or detection are held in quarantine for review, not passed to analysts. | Bad test records land in quarantine, never in analyst output. | Must |
| BR-13 | Every run reconciles: rows in = rows out + rows quarantined. | Run report shows matching counts; a mismatch fails the run. | Must |
| BR-14 | Columns analysts do not need are dropped, not masked. | Output schema is agreed with the analytics team. | Should |
| BR-15 | Small groups are hidden in aggregate outputs. | Groups below the agreed threshold (proposed 10) are suppressed. | Should |

## Non-functional requirements

| ID | Area | Requirement |
| --- | --- | --- |
| NFR-01 | Schedule | Runs monthly; masked data ready by the 5th of each month. |
| NFR-02 | Volume | Handles about 11 million PPP rows plus a growing complaints file without manual steps. |
| NFR-03 | Retention | Raw files deleted 30 days after ingestion (see C-03). |
| NFR-04 | Logging | Logs and error messages contain no personal data. |
| NFR-05 | Key management | Encryption keys held in a managed key service; access limited to named roles. |
| NFR-06 | Key rotation | Keys rotated every year (see C-01). |
| NFR-07 | Access reviews | Access rights reviewed on a set schedule; leavers removed promptly. |
| NFR-08 | Test data | Development and testing use synthetic data, never real personal data. |
| NFR-09 | Monitoring | Each run produces a report: row counts, quarantine counts, detection counts per PII type, run time. |

## Constraints

- **No external APIs for raw data.** No personal data is sent to any external service, AI or otherwise. Any component that sees raw data runs inside Ledgerline's environment. An AI step for free text is allowed only with a self-hosted model.
- **Partner contract terms.** Bank partner contracts may set stricter security terms than the law. The design must meet them once confirmed (Q-02).
- **Regulation.** Applicable rules are to be confirmed by Legal, including India's DPDP Act and US rules that bind the bank partners (Q-01).
- **Public data still counts.** PPP names and addresses are treated as personal data even though they are published.

## Conflicts to resolve

Three requirements pull against each other. Each needs a client decision before sign-off.

| ID | Conflict | Options | Recommendation |
| --- | --- | --- | --- |
| C-01 | Yearly key rotation (NFR-06) changes every masked value, which breaks joins across years (BR-05). | A: re-mask all history with the new key each year. B: keep old keys for unmasking only and re-mask history in the background. C: use a separate long-lived key for join tokens. | B, reviewed with Security |
| C-02 | Keeping ZIP code readable (BR-03) lets ZIP + industry code + loan amount + jobs identify a sole trader. | A: keep 3-digit ZIP only. B: band loan amounts and job counts. C: keep full ZIP but suppress small groups (BR-15). | A + C |
| C-03 | Deleting raw files after 30 days (NFR-03) conflicts with auditors asking to prove what was processed. | A: keep audit logs, run reports and file checksums for the audit period; delete raw files at 30 days. B: keep raw files longer in locked storage. | A |

## Decisions

| ID | Decision | Date | Reason |
| --- | --- | --- | --- |
| D-01 | The BR-08 recall target applies to prose and narrative documents. Machine-readable formats are measured and reported, but not gated. Document types not on the structured list count as prose. | 12 Dec 2026 | Free-text detection is used on narratives such as CFPB complaints. Structured data, such as the PPP files, is protected by column policies. Benchmark results differed sharply by format (prose names 91.5%, SWIFT/FIX/EDI 54–64%). |

## Assumptions and open questions

**Assumptions**

- Both datasets are downloaded from official public sources at run time.
- Analysts work only with the masked output and aggregate reports.
- Ledgerline provides the hosting environment and key management service.

**Open questions**

| ID | Question | Owner |
| --- | --- | --- |
| Q-01 | Which laws apply: India's DPDP Act, US rules binding the bank partners, others? | Legal |
| Q-02 | Do partner contracts require SOC 2 or ISO 27001 evidence, or data residency? | Meera Iyer |
| Q-03 | Can US-sourced data be processed and stored in India? | Legal |
| Q-04 | Is the SBA loan number classed as sensitive? | Meera Iyer |
| Q-05 | How long must audit logs and masked outputs be kept? | Meera Iyer |
| Q-06 | How are borrower correction or deletion requests handled? | Meera Iyer |
| Q-07 | If unmasked data leaks, who must be told, and how fast? | Legal |
| Q-08 | Where does masked data go next (BI tools, exports), and are exports controlled? | Analytics lead |
| Q-09 | What is the existing stack, budget and deadline? | CTO |
| Q-10 | Who owns the pipeline after handover? | CTO |

## Success criteria and sign-off

The project is complete when:

1. All Must requirements pass their acceptance tests.
2. Analysts deliver one monthly lender-risk report from masked data only, on time by the 5th.
3. Detection recall is at least 95% for names and addresses on the labelled test set.
4. A sample audit shows every unmasking event was approved and logged.
5. Conflicts C-01 to C-03 and open questions Q-01 to Q-10 are closed.

| Approver | Role | Decision | Date |
| --- | --- | --- | --- |
| Meera Iyer | Head of Data Privacy & Compliance | | |
| CTO | Chief Technology Officer | | |
