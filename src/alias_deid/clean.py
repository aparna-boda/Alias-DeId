"""Clean and validate raw rows. Bad rows go to quarantine with reason codes.

Reason codes are short and contain no data values, so they are safe to log.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

_DIGITS = re.compile(r"^\d+$")
_STATE = re.compile(r"^[A-Z]{2}$")
_ZIP = re.compile(r"^(\d{3,5})(?:-\d{4})?$")
_DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y")


def _amount(text: str) -> float | None:
    try:
        return float(text.replace("$", "").replace(",", ""))
    except ValueError:
        return None


def _date(text: str) -> str | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC).date().isoformat()
        except ValueError:
            continue
    return None


def clean_ppp_row(
    row: dict[str, str], required: tuple[str, ...]
) -> tuple[dict[str, str], list[str]]:
    """Return (cleaned row, reasons). An empty reasons list means the row is good."""
    r = {k: (v or "").strip() for k, v in row.items()}
    reasons: list[str] = []

    for col in required:
        if not r.get(col):
            reasons.append(f"missing:{col}")

    if r.get("LoanNumber") and not _DIGITS.match(r["LoanNumber"]):
        reasons.append("bad_format:LoanNumber")

    if r.get("BorrowerState"):
        r["BorrowerState"] = r["BorrowerState"].upper()
        if not _STATE.match(r["BorrowerState"]):
            reasons.append("bad_format:BorrowerState")

    if r.get("BorrowerZip"):
        m = _ZIP.match(r["BorrowerZip"])
        if m:
            # Spreadsheets drop leading zeros (02134 -> 2134); restore them.
            r["BorrowerZip"] = m.group(1).zfill(5)
        else:
            reasons.append("bad_format:BorrowerZip")

    for col in ("InitialApprovalAmount", "CurrentApprovalAmount"):
        if r.get(col):
            amt = _amount(r[col])
            if amt is None:
                reasons.append(f"bad_format:{col}")
            elif amt < 0:
                reasons.append(f"out_of_range:{col}")
            else:
                r[col] = f"{amt:.2f}"

    if r.get("DateApproved"):
        iso = _date(r["DateApproved"])
        if iso is None:
            reasons.append("bad_format:DateApproved")
        else:
            r["DateApproved"] = iso

    if r.get("JobsReported") and not _DIGITS.match(r["JobsReported"]):
        reasons.append("bad_format:JobsReported")

    if r.get("BorrowerName"):
        r["BorrowerName"] = re.sub(r"\s+", " ", r["BorrowerName"])

    return r, reasons


_CFPB_ZIP = re.compile(r"^(\d{3})(\d{2}|XX)?(?:-\d{4})?$", re.IGNORECASE)


def clean_cfpb_row(
    row: dict[str, str], required: tuple[str, ...]
) -> tuple[dict[str, str], list[str]]:
    """CFPB complaints: IDs, dates, state and the CFPB's 5-digit / 3-digit / blank ZIPs."""
    r = {k: (v or "").strip() for k, v in row.items()}
    reasons = [f"missing:{col}" for col in required if not r.get(col)]

    if r.get("Complaint ID") and not _DIGITS.match(r["Complaint ID"]):
        reasons.append("bad_format:Complaint ID")

    for col in ("Date received", "Date sent to company"):
        if r.get(col):
            iso = _date(r[col])
            if iso is None:
                reasons.append(f"bad_format:{col}")
            else:
                r[col] = iso

    if r.get("State"):
        r["State"] = r["State"].upper()
        if not _STATE.match(r["State"]):
            reasons.append("bad_format:State")

    if r.get("ZIP code"):
        m = _CFPB_ZIP.match(r["ZIP code"])
        if m:
            r["ZIP code"] = m.group(1) + (m.group(2) or "").upper()
        else:
            reasons.append("bad_format:ZIP code")

    return r, reasons
