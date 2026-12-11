"""Find PII inside free text (for example CFPB complaint narratives).

Two layers:
1. RegexDetector: structured identifiers (emails, phone numbers, SSNs, EINs,
   card numbers with a Luhn check, account numbers next to a keyword).
   Fast, no dependencies, runs everywhere.
2. PresidioDetector (optional, `pip install alias-deid[ner]`): adds named
   entities such as PERSON and LOCATION using Microsoft Presidio. Runs
   locally, so no raw text leaves the environment (BRD constraint).

CFPB already replaces many details with 'XXXX'. Those placeholders contain
no digits or letters of real data, so they are left alone.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from .masking import Masker


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str
    priority: int = 0

    @property
    def length(self) -> int:
        return self.end - self.start


class Detector(Protocol):
    def detect(self, text: str) -> list[Span]: ...


def luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# (kind, pattern, priority). Higher priority wins when spans overlap.
# --- Street addresses -------------------------------------------------------
# Presidio has no street-address recogniser (benchmark baseline: 4.4% recall),
# so addresses get their own patterns. A street needs a house number, at least
# one name word and a street-type word ("Main Street"), which keeps phrases
# like "3 Way split" or "10 Business Days" from matching. The city, state and
# ZIP that often follow are included in the span, because they are part of
# what identifies the address.
# USPS street suffixes (full names and standard abbreviations) plus common UK
# ones. The benchmark showed most missed addresses used suffixes outside a
# short list (Shoals, Ports, Crossroad, Vista, ...).
_SUFFIX_WORDS = [
    "Crossroads",
    "Expressway",
    "Extensions",
    "Throughway",
    "Trafficway",
    "Boulevard",
    "Crossroad",
    "Extension",
    "Junctions",
    "Mountains",
    "Stravenue",
    "Underpass",
    "Causeway",
    "Crescent",
    "Crossing",
    "Junction",
    "Motorway",
    "Mountain",
    "Overpass",
    "Parkways",
    "Turnpike",
    "Villages",
    "Centers",
    "Circles",
    "Commons",
    "Corners",
    "Estates",
    "Freeway",
    "Gardens",
    "Gateway",
    "Harbors",
    "Heights",
    "Highway",
    "Islands",
    "Landing",
    "Meadows",
    "Mission",
    "Orchard",
    "Parkway",
    "Passage",
    "Prairie",
    "Springs",
    "Squares",
    "Station",
    "Streets",
    "Terrace",
    "Trailer",
    "Valleys",
    "Viaduct",
    "Village",
    "Arcade",
    "Avenue",
    "Bluffs",
    "Bottom",
    "Branch",
    "Bridge",
    "Brooks",
    "Bypass",
    "Canyon",
    "Center",
    "Circle",
    "Cliffs",
    "Common",
    "Corner",
    "Course",
    "Courts",
    "Divide",
    "Drives",
    "Estate",
    "Fields",
    "Forest",
    "Forges",
    "Garden",
    "Greens",
    "Groves",
    "Harbor",
    "Hollow",
    "Island",
    "Knolls",
    "Lights",
    "Manors",
    "Meadow",
    "Parade",
    "Plains",
    "Points",
    "Radial",
    "Rapids",
    "Ridges",
    "Shoals",
    "Shores",
    "Skyway",
    "Spring",
    "Square",
    "Stream",
    "Street",
    "Summit",
    "Tunnel",
    "Unions",
    "Valley",
    "Alley",
    "Annex",
    "Bayou",
    "Beach",
    "Bluff",
    "Brook",
    "Burgs",
    "Cliff",
    "Close",
    "Court",
    "Coves",
    "Creek",
    "Crest",
    "Curve",
    "Drive",
    "Drove",
    "Falls",
    "Ferry",
    "Field",
    "Flats",
    "Fords",
    "Forge",
    "Forks",
    "Glens",
    "Green",
    "Grove",
    "Haven",
    "Hills",
    "Inlet",
    "Knoll",
    "Lakes",
    "Light",
    "Locks",
    "Lodge",
    "Manor",
    "Mills",
    "Mount",
    "Parks",
    "Pines",
    "Place",
    "Plain",
    "Plaza",
    "Point",
    "Ports",
    "Ranch",
    "Rapid",
    "Ridge",
    "River",
    "Roads",
    "Route",
    "Shoal",
    "Shore",
    "Spurs",
    "Trace",
    "Track",
    "Trail",
    "Union",
    "Views",
    "Ville",
    "Vista",
    "Walks",
    "Wells",
    "Bend",
    "Blvd",
    "Burg",
    "Camp",
    "Cape",
    "Club",
    "Cove",
    "Cres",
    "Crse",
    "Cswy",
    "Dale",
    "Expy",
    "Flat",
    "Ford",
    "Fork",
    "Fort",
    "Frst",
    "Gate",
    "Gdns",
    "Glen",
    "Gtwy",
    "Hill",
    "Holw",
    "Isle",
    "Keys",
    "Lake",
    "Land",
    "Lane",
    "Lndg",
    "Loaf",
    "Lock",
    "Loop",
    "Mall",
    "Mews",
    "Mill",
    "Mtwy",
    "Neck",
    "Opas",
    "Orch",
    "Oval",
    "Park",
    "Pass",
    "Path",
    "Pike",
    "Pine",
    "Pkwy",
    "Port",
    "Psge",
    "Radl",
    "Ramp",
    "Rest",
    "Rise",
    "Rnch",
    "Road",
    "Skwy",
    "Spur",
    "Stra",
    "Strm",
    "Tpke",
    "Trak",
    "Trce",
    "Trfy",
    "Trlr",
    "Trwy",
    "Tunl",
    "Upas",
    "Vdct",
    "View",
    "Walk",
    "Wall",
    "Ways",
    "Well",
    "Wynd",
    "Xing",
    "Aly",
    "Anx",
    "Arc",
    "Ave",
    "Bch",
    "Blf",
    "Bnd",
    "Brg",
    "Brk",
    "Btm",
    "Byp",
    "Byu",
    "Cir",
    "Clb",
    "Clf",
    "Cor",
    "Cpe",
    "Crk",
    "Ctr",
    "Cyn",
    "Dam",
    "Est",
    "Ext",
    "Fld",
    "Fls",
    "Flt",
    "Frd",
    "Frg",
    "Frk",
    "Fry",
    "Fwy",
    "Gdn",
    "Gln",
    "Grn",
    "Grv",
    "Hbr",
    "Hts",
    "Hvn",
    "Hwy",
    "Jct",
    "Key",
    "Knl",
    "Lck",
    "Ldg",
    "Lgt",
    "Mdw",
    "Mnr",
    "Msn",
    "Mtn",
    "Nck",
    "Pln",
    "Plz",
    "Pne",
    "Prt",
    "Rdg",
    "Riv",
    "Row",
    "Rpd",
    "Rst",
    "Rte",
    "Rue",
    "Run",
    "Shl",
    "Shr",
    "Smt",
    "Spg",
    "Sta",
    "Ter",
    "Trl",
    "Via",
    "Vis",
    "Vlg",
    "Vly",
    "Way",
    "Av",
    "Br",
    "Cp",
    "Ct",
    "Cv",
    "Dl",
    "Dm",
    "Dr",
    "Dv",
    "Ft",
    "Hl",
    "Is",
    "Ky",
    "Lf",
    "Lk",
    "Ln",
    "Ml",
    "Mt",
    "Pl",
    "Pr",
    "Pt",
    "Rd",
    "Sq",
    "St",
    "Un",
    "Vl",
    "Vw",
    "Wl",
]
# Title case or upper case only ("Shoals", "SHOALS"): lower-case words such as
# "points" or "way" are too common in ordinary sentences.
_SUFFIX = r"(?:" + "|".join(_SUFFIX_WORDS + [w.upper() for w in _SUFFIX_WORDS]) + r")\.?"
_NAME_WORD = r"(?:[A-Z][A-Za-z'.-]*|\d{1,3}(?:st|nd|rd|th))"
_UNIT = (
    r"(?:,?\s*(?:Apt|Apartment|Suite|Ste|Unit|Floor|Fl|Room|Rm|Bldg|Building|#)"
    r"\.?\s*#?[A-Za-z0-9-]+)"
)
_CITY = r"[A-Z][A-Za-z.'-]+(?:\s[A-Z][A-Za-z.'-]+){0,2}"
_US_TAIL = rf"(?:[,\n]\s*{_CITY},?\s+[A-Z]{{2}}\s+\d{{5}}(?:-\d{{4}})?)"
_UK_POSTCODE = r"[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}"
_UK_TAIL = rf"(?:[,\n]\s*{_CITY},?\s+{_UK_POSTCODE})"
_ZIP_FIRST_TAIL = rf"(?:[,\n]\s*\d{{4,5}},?\s+{_CITY})"
_CA_TAIL = rf"(?:[,\n]\s*{_CITY},\s*[A-Z]{{2}},?\s+[A-Z]\d[A-Z]\s?\d[A-Z]\d)"
_CITY_TAIL = rf"(?:[,\n]\s*{_CITY}(?=[,.;:)\n]|\s+(?:and|or|is|was|to|in|for)\b|$))"
_STREET = (
    rf"\b\d{{1,6}}[A-Za-z]?(?:-\d{{1,6}})?\s+"
    rf"(?:(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)\.?\s+)?"
    rf"{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,3}}\s+{_SUFFIX}"
    rf"(?:\s+(?:N|S|E|W|NE|NW|SE|SW)\b\.?)?"
    rf"{_UNIT}?(?:{_US_TAIL}|{_CA_TAIL}|{_UK_TAIL}|{_ZIP_FIRST_TAIL}|{_CITY_TAIL})?"
)
# Continental style: "Hauptstraße 12", "Rue de Rivoli 45", "Via Roma 3, 00184 Roma"
_EURO_STREET_WORD = (
    r"(?:[A-ZÄÖÜ][a-zäöüß]+(?:straße|strasse|gasse|weg|platz|allee|ring|laan|straat|"
    r"gracht|plein|gatan|vägen|gränd)"
    r"|(?:Rue|Avenue|Boulevard|Via|Viale|Piazza|Corso|Calle|Avenida|Paseo|Plaza|Rua)"
    r"(?:\s+(?:de|del|della|di|la|le|les|du|des|da|dos|von|van|der))*(?:\s+[A-ZÀ-Ý][\w'-]+){1,3})"
)
_EURO = (
    rf"(?:\b\d{{1,4}},?\s+{_EURO_STREET_WORD}|{_EURO_STREET_WORD},?\s+\d{{1,4}}[a-z]?\b)"
    rf"(?:,\s*\d{{4,5}}\s+{_CITY})?"
)
_PO_BOX = r"\bP\.?\s?O\.?\s*Box\s+\d{1,6}(?:{tail})?".replace("{tail}", _US_TAIL)

_PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    ("ADDRESS", re.compile(_STREET), 32),
    ("ADDRESS", re.compile(_EURO), 32),
    ("ADDRESS", re.compile(_PO_BOX, re.IGNORECASE), 32),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), 50),
    ("SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), 45),
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), 40),
    ("EIN", re.compile(r"\b\d{2}-\d{7}\b"), 35),
    (
        "ACCOUNT",
        re.compile(
            r"(?i)\b(?:account|acct|a/c|loan)\s*(?:number|no\.?|#)?\s*(?:ending\s+in\s+)?[:#]?\s*"
            r"(\d{4,17})\b"
        ),
        30,
    ),
    ("PHONE", re.compile(r"(?<!\d)(?:\+1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]\d{4}(?!\d)"), 20),
]


class RegexDetector:
    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for kind, pattern, prio in _PATTERNS:
            for m in pattern.finditer(text):
                if kind == "CARD" and not luhn_ok(re.sub(r"\D", "", m.group())):
                    continue
                if kind == "ACCOUNT":
                    spans.append(Span(m.start(1), m.end(1), kind, prio))
                elif kind == "ADDRESS":
                    end = m.start() + len(m.group().rstrip(".,; \n"))
                    spans.append(Span(m.start(), end, kind, prio))
                else:
                    spans.append(Span(m.start(), m.end(), kind, prio))
        return spans


class PresidioDetector:
    """Named-entity detection with Microsoft Presidio. Optional dependency."""

    ENTITIES = ("PERSON", "LOCATION", "US_BANK_NUMBER", "US_DRIVER_LICENSE", "IBAN_CODE")

    def __init__(self, score_threshold: float = 0.5, model: str | None = None) -> None:
        """model: a spaCy model name; defaults to $ALIAS_DEID_SPACY_MODEL or en_core_web_lg."""
        try:
            from presidio_analyzer import AnalyzerEngine
            from presidio_analyzer.nlp_engine import NlpEngineProvider
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("install the NER extra: pip install 'alias-deid[ner]'") from exc
        import os

        model = model or os.environ.get("ALIAS_DEID_SPACY_MODEL", "en_core_web_lg")
        nlp = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": model}],
            }
        ).create_engine()
        self._engine = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
        self._threshold = score_threshold

    def detect(self, text: str) -> list[Span]:  # pragma: no cover - needs model download
        results = self._engine.analyze(text=text, entities=list(self.ENTITIES), language="en")
        return [
            Span(r.start, r.end, r.entity_type, 10) for r in results if r.score >= self._threshold
        ]


def resolve_overlaps(spans: Iterable[Span]) -> list[Span]:
    """Keep the best non-overlapping spans: higher priority first, then longer."""
    chosen: list[Span] = []
    for s in sorted(spans, key=lambda s: (-s.priority, -s.length, s.start)):
        if all(s.end <= c.start or s.start >= c.end for c in chosen):
            chosen.append(s)
    return sorted(chosen, key=lambda s: s.start)


def scrub_text(
    text: str, masker: Masker, detectors: Iterable[Detector] = (RegexDetector(),)
) -> tuple[str, Counter[str]]:
    """Replace each detected span with [KIND:alias]. Returns the text and counts per kind."""
    if not text:
        return text, Counter()
    spans = resolve_overlaps(s for d in detectors for s in d.detect(text))
    counts: Counter[str] = Counter()
    out, pos = [], 0
    for s in spans:
        out.append(text[pos : s.start])
        alias = masker.mask(text[s.start : s.end], f"text_{s.kind.lower()}")
        out.append(f"[{s.kind}:{alias}]")
        counts[s.kind] += 1
        pos = s.end
    out.append(text[pos:])
    return "".join(out), counts
