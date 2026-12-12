"""Generate synthetic PPP-shaped data with realistic problems.

All names, addresses and numbers are invented. The generator injects the
problems seen in the real files: sole traders' personal names as business
names, inconsistent casing and spacing, ZIP codes that lost leading zeros,
duplicates across files, missing fields, bad amounts and dates, and
special-category columns that should be dropped.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

HEADER = [
    "LoanNumber",
    "DateApproved",
    "BorrowerName",
    "BorrowerAddress",
    "BorrowerCity",
    "BorrowerState",
    "BorrowerZip",
    "LoanStatus",
    "InitialApprovalAmount",
    "CurrentApprovalAmount",
    "ServicingLenderName",
    "ServicingLenderState",
    "OriginatingLender",
    "JobsReported",
    "NAICSCode",
    "BusinessType",
    "Race",
    "Ethnicity",
    "Gender",
    "Veteran",
]

FIRST = ["Maria", "James", "Priya", "Chen", "Ahmed", "Laura", "Diego", "Grace", "Omar", "Ruth"]
LAST = ["Alvarez", "Okafor", "Nguyen", "Smith", "Patel", "Kowalski", "Haddad", "Brown", "Ito"]
COMPANIES = [
    "Blue Harbor Bakery LLC",
    "Summit Auto Repair Inc",
    "Greenleaf Landscaping",
    "Northstar Dental PC",
    "Riverbend Plumbing Co",
    "Lakeside Cafe LLC",
]
STREETS = ["Main St", "Oak Ave", "Pine Rd", "Maple Dr", "Cedar Ln", "Elm St"]
CITIES = [
    ("Boston", "MA", "02134"),
    ("Newark", "NJ", "07102"),
    ("Austin", "TX", "78701"),
    ("Denver", "CO", "80202"),
    ("Fresno", "CA", "93721"),
]
LENDERS = [
    "First Prairie Bank",
    "Harbor Community Credit Union",
    "Cascade National Bank",
    "Keystone Lending Corp",
]
BUSINESS_TYPES = [
    "Sole Proprietorship",
    "Limited Liability Company(LLC)",
    "Corporation",
    "Self-Employed Individuals",
]


def _borrower(rng: random.Random) -> tuple[str, str]:
    if rng.random() < 0.45:  # sole trader: the business name is a person's name
        return f"{rng.choice(FIRST)} {rng.choice(LAST)}", rng.choice(BUSINESS_TYPES[::3])
    return rng.choice(COMPANIES), rng.choice(BUSINESS_TYPES[1:3])


def make_rows(n: int, seed: int = 7, start_loan: int = 1000000000) -> list[dict[str, str]]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        name, btype = _borrower(rng)
        city, state, zipc = rng.choice(CITIES)
        amt = round(rng.uniform(1000, 350000), 2)
        rows.append(
            {
                "LoanNumber": str(start_loan + i),
                "DateApproved": f"{rng.randint(4, 12):02d}/{rng.randint(1, 28):02d}/2020",
                "BorrowerName": name,
                "BorrowerAddress": f"{rng.randint(1, 9999)} {rng.choice(STREETS)}",
                "BorrowerCity": city,
                "BorrowerState": state,
                "BorrowerZip": zipc,
                "LoanStatus": rng.choice(["Paid in Full", "Exemption 4", "Charged Off"]),
                "InitialApprovalAmount": f"{amt:.2f}",
                "CurrentApprovalAmount": f"{amt:.2f}",
                "ServicingLenderName": rng.choice(LENDERS),
                "ServicingLenderState": rng.choice(["MA", "NY", "TX"]),
                "OriginatingLender": rng.choice(LENDERS),
                "JobsReported": str(rng.randint(1, 60)),
                "NAICSCode": rng.choice(["722511", "811111", "561730", "621210", "238220"]),
                "BusinessType": btype,
                "Race": "Unanswered",
                "Ethnicity": "Unknown/NotStated",
                "Gender": rng.choice(["Male Owned", "Female Owned", "Unanswered"]),
                "Veteran": rng.choice(["Non-Veteran", "Unanswered"]),
            }
        )
    return rows


def add_mess(rows: list[dict[str, str]], seed: int = 11) -> list[dict[str, str]]:
    """Inject real-world problems into a copy of the rows."""
    rng = random.Random(seed)
    rows = [dict(r) for r in rows]
    for r in rows:
        roll = rng.random()
        if roll < 0.05:
            r["BorrowerName"] = "  " + r["BorrowerName"].lower() + "  "  # casing, spaces
        elif roll < 0.08:
            r["BorrowerZip"] = r["BorrowerZip"].lstrip("0")  # lost leading zero
        elif roll < 0.10:
            r["BorrowerName"] = ""  # missing required field
        elif roll < 0.12:
            r["InitialApprovalAmount"] = "N/A"  # bad amount
        elif roll < 0.13:
            r["DateApproved"] = "2020/31/12"  # bad date
        elif roll < 0.15:
            r["InitialApprovalAmount"] = "$" + f"{float(r['InitialApprovalAmount']):,.2f}"
    return rows


def write_sample(out_dir: Path, n: int = 1000, seed: int = 7) -> list[Path]:
    """Write two overlapping files, like PPP's split release (duplicates across files)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = add_mess(make_rows(n, seed=seed))
    overlap = max(1, n // 20)
    parts = [rows[: n // 2 + overlap], rows[n // 2 :]]
    paths = []
    for i, part in enumerate(parts, start=1):
        p = out_dir / f"ppp_sample_part{i}.csv"
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=HEADER)
            w.writeheader()
            w.writerows(part)
        paths.append(p)
    return paths


# --- CFPB complaints ---------------------------------------------------------

CFPB_HEADER = [
    "Date received",
    "Product",
    "Sub-product",
    "Issue",
    "Sub-issue",
    "Consumer complaint narrative",
    "Company public response",
    "Company",
    "State",
    "ZIP code",
    "Tags",
    "Consumer consent provided?",
    "Submitted via",
    "Date sent to company",
    "Company response to consumer",
    "Timely response?",
    "Consumer disputed?",
    "Complaint ID",
]

_PRODUCTS = [
    ("Credit card", "General-purpose credit card or charge card", "Problem with a purchase"),
    ("Mortgage", "Conventional home mortgage", "Trouble during payment process"),
    ("Debt collection", "Medical debt", "Attempts to collect debt not owed"),
    ("Checking or savings account", "Checking account", "Managing an account"),
    ("Student loan", "Federal student loan servicing", "Dealing with your lender or servicer"),
]
_COMPANIES = [
    "First Prairie Bank",
    "Cascade National Bank",
    "Keystone Lending Corp",
    "Harbor Community Credit Union",
    "Summit Card Services",
]
# "{{${amount}}}" renders as CFPB's own amount style, e.g. "{$512.40}".
_NARRATIVES = [
    (
        "On XX/XX/XXXX I was charged {{${amount}}} for a purchase I did not make. "
        "I called XXXX several times and nobody helped.{leak}"
    ),
    (
        "My payment of {{${amount}}} was posted late even though I paid on XX/XX/XXXX. "
        "The representative XXXX XXXX said it would be fixed.{leak} It was not."
    ),
    (
        "The company keeps calling about a debt I do not owe.{leak} "
        "I sent a letter on XX/XX/XXXX disputing it."
    ),
    "I was told my account would be closed with no fees, but I was billed {{${amount}}}.{leak}",
]


def _luhn_card(rng: random.Random) -> str:
    digits = [4] + [rng.randint(0, 9) for _ in range(14)]
    total = 0
    for i, d in enumerate(reversed(digits)):
        d = d * 2 if i % 2 == 0 else d
        total += d - 9 if d > 9 else d
    digits.append((10 - total % 10) % 10)
    s = "".join(map(str, digits))
    return " ".join(s[i : i + 4] for i in range(0, 16, 4))


def _leak(rng: random.Random) -> tuple[str, str] | None:
    """An identifier that slipped past CFPB's scrubbing: (sentence, the identifier)."""
    kind = rng.choice(["name", "phone", "email", "account", "address", "card", None, None])
    if kind == "name":
        v = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        return f" My name is {v}.", v
    if kind == "phone":
        v = f"({rng.randint(201, 989)}) {rng.randint(200, 999)}-{rng.randint(1000, 9999)}"
        return f" You can reach me at {v}.", v
    if kind == "email":
        v = f"{rng.choice(FIRST).lower()}.{rng.choice(LAST).lower()}@example.com"
        return f" My email is {v}.", v
    if kind == "account":
        v = str(rng.randint(10_000_000, 99_999_999))
        return f" My account number {v} was frozen.", v
    if kind == "address":
        city, state, zipc = rng.choice(CITIES)
        v = f"{rng.randint(10, 9999)} {rng.choice(STREETS)}, {city}, {state} {zipc}"
        return f" I live at {v}.", v
    if kind == "card":
        v = _luhn_card(rng)
        return f" The card {v} was charged twice.", v
    return None


def make_cfpb_rows(
    n: int, seed: int = 21, start_id: int = 9_000_000
) -> tuple[list[dict[str, str]], list[str]]:
    """Synthetic complaints plus the list of identifiers leaked into narratives."""
    rng = random.Random(seed)
    rows, leaked = [], []
    for i in range(n):
        product, sub, issue = rng.choice(_PRODUCTS)
        _, state, zipc = rng.choice(CITIES)
        leak = _leak(rng)
        if leak:
            leaked.append(leak[1])
        narrative = rng.choice(_NARRATIVES).format(
            amount=f"{rng.uniform(20, 3000):.2f}", leak=leak[0] if leak else ""
        )
        consent = rng.random() < 0.7
        rows.append(
            {
                "Date received": f"{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}/2024",
                "Product": product,
                "Sub-product": sub,
                "Issue": issue,
                "Sub-issue": "",
                "Consumer complaint narrative": narrative if consent else "",
                "Company public response": rng.choice(
                    ["", "Company has responded to the consumer"]
                ),
                "Company": rng.choice(_COMPANIES),
                "State": state,
                "ZIP code": rng.choice([zipc, zipc[:3] + "XX", ""]),
                "Tags": rng.choice(["", "", "Older American", "Servicemember"]),
                "Consumer consent provided?": "Consent provided"
                if consent
                else "Consent not provided",
                "Submitted via": rng.choice(["Web", "Phone", "Referral"]),
                "Date sent to company": f"{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}/2024",
                "Company response to consumer": "Closed with explanation",
                "Timely response?": rng.choice(["Yes", "No"]),
                "Consumer disputed?": "N/A",
                "Complaint ID": str(start_id + i),
            }
        )
        if not consent and leak:
            leaked.pop()  # no narrative published, nothing leaked
    return rows, leaked


def add_cfpb_mess(rows: list[dict[str, str]], seed: int = 22) -> list[dict[str, str]]:
    rng = random.Random(seed)
    rows = [dict(r) for r in rows]
    for r in rows:
        roll = rng.random()
        if roll < 0.03:
            r["Company"] = ""  # missing required field
        elif roll < 0.05:
            r["Date received"] = "2024/13/45"  # bad date
        elif roll < 0.06:
            r["ZIP code"] = "9X1"  # bad ZIP
        elif roll < 0.08:
            r["State"] = r["State"].lower()  # casing
    rows += [dict(r) for r in rng.sample(rows, max(1, len(rows) // 25))]  # duplicates
    return rows


def write_cfpb_sample(out_dir: Path, n: int = 1000, seed: int = 21) -> tuple[list[Path], list[str]]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, leaked = make_cfpb_rows(n, seed=seed)
    rows = add_cfpb_mess(rows)
    p = out_dir / "cfpb_sample.csv"
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CFPB_HEADER)
        w.writeheader()
        w.writerows(rows)
    return [p], leaked
