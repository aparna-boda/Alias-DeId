"""Find names and addresses by their place in structured text.

The benchmark showed name recall of 85-90% in prose but 24-59% in structured
formats (CSV, EDI, FpML/XML, SWIFT), where NER models have no sentence
context. In those formats the structure itself says what a value is: a CSV
column headed "Customer Name", an XML tag <PartyName>, a JSON key "name",
an X12 EDI NM1 segment, or a SWIFT :59: beneficiary field. This detector
reads that structure instead of guessing from context.
"""

from __future__ import annotations

import csv
import io
import re

from .detect import Span

# Above cue-word names (15) and NER (10). Addresses from a field rank just above
# the ADDRESS regex (32): the field marks out the whole address, while the regex
# may stop at the street.
PRIORITY = {"PERSON": 16, "ADDRESS": 33}

# Field names that hold a person (or a party that may be a sole trader).
_NAME_FIELD = re.compile(
    r"(?i)(?:^|[_\s.-])(?:full_?name|first_?name|last_?name|given_?name|surname|family_?name|"
    r"name|customer|client|holder|account_?holder|card_?holder|beneficiary|payee|payer|"
    r"contact|employee|borrower|applicant|owner|signatory|insured|policyholder|patient|"
    r"recipient|sender|guarantor|cosigner|co_?borrower|trader|agent|representative|"
    r"debtor|creditor|party_?name|person)(?:$|[_\s.-])"
)
_NOT_PERSON_FIELD = re.compile(
    r"(?i)(?:company|bank|file|product|plan|branch|business|institution|org|"
    r"entity|vendor|merchant|_id$|\bid$|number|code|type|status|date|email|phone|user[_\s]?name|login)"
)
_ADDRESS_FIELD = re.compile(r"(?i)(?:street|address|addr)(?!.*(?:email|e-mail|ip|mac))")
_HAS_LETTER = re.compile(r"[A-Za-z]")


def _field_kind(field: str) -> str | None:
    f = field.strip().strip("\"'")
    if _ADDRESS_FIELD.search(f):
        return "ADDRESS"
    if _NAME_FIELD.search(f) and not _NOT_PERSON_FIELD.search(f):
        return "PERSON"
    return None


def _value_ok(value: str) -> bool:
    v = value.strip()
    return 1 < len(v) <= 80 and bool(_HAS_LETTER.search(v)) and not v.startswith(("http", "<"))


# --- key/value: XML tags, JSON / YAML / "Label: value" lines -------------------
_XML = re.compile(r"<(?:[\w-]+:)?([A-Za-z][\w.-]*)(?:\s[^>]*)?>([^<>\n]{1,80})</(?:[\w-]+:)?\1>")
_JSON = re.compile(r"\"([A-Za-z][\w .-]{0,40})\"\s*:\s*\"([^\"\n]{1,80})\"")
_KV = re.compile(r"(?m)^[ \t-]*([A-Za-z][\w .'/-]{0,40}?)[ \t]*[:=][ \t]*([^\n:=]{2,80})$")

# --- X12 EDI: N1*BT*Name~  NM1*IL*1*Last*First*Middle~  N3*Street~ -----------
_EDI_N1 = re.compile(r"\bN1\*[A-Z0-9]{2}\*([^*~\n]+)")
_EDI_NM1 = re.compile(r"\bNM1\*[A-Z0-9]{2}\*1\*([^*~\n]+(?:\*[^*~\n]*){0,2})")
_EDI_PER = re.compile(r"\bPER\*[A-Z0-9]{2}\*([^*~\n]+)")
_EDI_N3 = re.compile(r"\bN3\*([^*~\n]+(?:\*[^*~\n]+)?)")

# --- SWIFT MT: :50K: ordering customer, :59: beneficiary ---------------------
# Format: optional "/account" line, then name line, then address lines.
_SWIFT_PARTY = re.compile(
    r"(?m)^:(?:50[AFK]?|59[AF]?):(?:/[^\n]*\n)?(?:\d/)?([^\n:]+)\n(?:(?:\d/)?([^\n:][^\n]*))?"
)


def _span(kind: str, start: int, value: str) -> Span:
    lead = len(value) - len(value.lstrip())
    v = value.strip().strip("\"'")
    inner = value.find(v, lead)
    return Span(start + inner, start + inner + len(v), kind, PRIORITY[kind])


def _key_value(text: str) -> list[Span]:
    spans = []
    for pattern in (_XML, _JSON, _KV):
        for m in pattern.finditer(text):
            kind = _field_kind(m.group(1))
            if kind and _value_ok(m.group(2)):
                spans.append(_span(kind, m.start(2), m.group(2)))
    return spans


def _edi(text: str) -> list[Span]:
    spans = []
    for pattern, kind in (
        (_EDI_N1, "PERSON"),
        (_EDI_NM1, "PERSON"),
        (_EDI_PER, "PERSON"),
        (_EDI_N3, "ADDRESS"),
    ):
        for m in pattern.finditer(text):
            if _value_ok(m.group(1)):
                spans.append(_span(kind, m.start(1), m.group(1)))
    return spans


# --- FIX protocol: tag=value pairs separated by | or SOH ----------------------
# Free-text tags hold party and contact names; a value of two or three name
# words (letters only, title case, optional initial) is treated as a person.
_FIX_MSG = re.compile(r"(?:^|[|\x01])(?:8=FIX|35=)")
_FIX_NAME = re.compile(
    r"(?:^|[|\x01])\d{1,5}=((?:[A-Z][a-z]+|[A-Z]\.)(?:[ _](?:Mc|Mac|O')?(?:[A-Z][a-z]+|[A-Z]\.)){1,3})"
    r"(?=[|\x01\n]|$)"
)


def _fix(text: str) -> list[Span]:
    if not _FIX_MSG.search(text):
        return []
    return [_span("PERSON", m.start(1), m.group(1)) for m in _FIX_NAME.finditer(text)]


def _swift(text: str) -> list[Span]:
    spans = []
    for m in _SWIFT_PARTY.finditer(text):
        if _value_ok(m.group(1)):
            spans.append(_span("PERSON", m.start(1), m.group(1)))
        if m.group(2) and _value_ok(m.group(2)):
            spans.append(_span("ADDRESS", m.start(2), m.group(2)))
    return spans


def _csv_blocks(text: str) -> list[Span]:
    """Header-aware CSV: mask cells in columns whose header names a person or address."""
    spans: list[Span] = []
    lines = text.split("\n")
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1

    i = 0
    while i < len(lines) - 1:
        header = lines[i]
        if header.count(",") < 1:
            i += 1
            continue
        cols = next(csv.reader(io.StringIO(header)), [])
        kinds = [_field_kind(c) for c in cols]
        if not any(kinds):
            i += 1
            continue
        j = i + 1
        while j < len(lines) and lines[j].count(",") >= 1:
            spans.extend(_csv_row(lines[j], offsets[j], kinds))
            j += 1
        i = j
    return spans


def _csv_row(line: str, base: int, kinds: list[str | None]) -> list[Span]:
    spans = []
    cells = next(csv.reader(io.StringIO(line)), [])
    pos = 0
    for idx, cell in enumerate(cells):
        at = line.find(cell, pos) if cell else -1
        if at >= 0:
            pos = at + len(cell)
        if idx < len(kinds) and kinds[idx] and at >= 0 and _value_ok(cell):
            spans.append(_span(kinds[idx], base + at, cell))
    return spans


class StructuredDetector:
    """Names and addresses identified by field names, tags and segment codes."""

    def detect(self, text: str) -> list[Span]:
        return _key_value(text) + _edi(text) + _fix(text) + _swift(text) + _csv_blocks(text)
