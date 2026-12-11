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
