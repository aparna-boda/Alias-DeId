# PII classification matrix — SBA PPP loan data

The policy that enforces this matrix lives in [`src/alias_deid/policies/ppp.toml`](../src/alias_deid/policies/ppp.toml). If the two ever disagree, the policy file is what runs.

## Classes

| Class | Meaning | Default treatment |
| --- | --- | --- |
| `public` | Safe to show anyone | Keep |
| `internal` | Business data with no link to a person | Keep |
| `quasi_identifier` | Harmless alone, identifying in combination | Keep, generalise or mask case by case |
| `pii` | Identifies a person directly | Mask (reversible alias) |
| `special_category` | Sensitive personal traits | Drop |

## Columns

Column names follow the public PPP FOIA CSV files. Check them against the header of the files you download; the release has changed shape over time. Columns not listed here are dropped by default (`unknown_columns = "drop"`).

| Column | Description | Class | Action | Why |
| --- | --- | --- | --- | --- |
| LoanNumber | SBA loan identifier | quasi_identifier | mask (`loan_number`) | Can be looked up on public SBA records; masked until BRD Q-04 is answered |
| DateApproved | Date the loan was approved | internal | keep | Needed for trends; standardised to ISO dates |
| BorrowerName | Borrower business name | pii | mask (`borrower_name`) | Sole proprietors' business names are personal names (BR-02) |
| BorrowerAddress | Borrower street address | pii | mask (`street_address`) | Locates a person or home business |
| BorrowerCity | Borrower city | quasi_identifier | keep | Needed for regional analysis |
| BorrowerState | Borrower state | public | keep | Needed for regional analysis |
| BorrowerZip | Borrower ZIP code | quasi_identifier | zip3 | ZIP + industry + amount + jobs can single out a sole trader (C-02) |
| LoanStatus | Paid in full, charged off, etc. | internal | keep | Core risk signal |
| InitialApprovalAmount | Amount first approved | quasi_identifier | keep | Core measure; banding under review (C-02 option B) |
| CurrentApprovalAmount | Amount after changes | quasi_identifier | keep | Core measure |
| ServicingLenderName | Lender servicing the loan | public | keep | Lender comparison is the point of the analysis (BR-04) |
| ServicingLenderState | Lender state | public | keep | |
| OriginatingLender | Lender that made the loan | public | keep | |
| JobsReported | Jobs the borrower reported | quasi_identifier | keep | Banding under review (C-02 option B) |
| NAICSCode | Industry code | quasi_identifier | keep | Needed for sector analysis |
| BusinessType | Legal form (LLC, sole proprietorship, ...) | internal | keep | |
| Race | Owner race (self-reported) | special_category | drop | Not needed for lender-risk analysis |
| Ethnicity | Owner ethnicity (self-reported) | special_category | drop | Not needed |
| Gender | Owner gender (self-reported) | special_category | drop | Not needed |
| Veteran | Owner veteran status | special_category | drop | Not needed |

## Rules the code enforces

- A `pii` or `special_category` column can never be set to `keep`; the policy fails to load.
- Every masked column must name a domain. Columns in the same domain share aliases and can be joined.
- Logs, run reports and the demask audit log never contain values from `pii` columns.
