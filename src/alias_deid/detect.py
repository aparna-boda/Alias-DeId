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
_CA_TAIL = rf"(?:[,\n]\s*{_CITY},\s*[A-Z]{{2}},?\s*[A-Z]\d[A-Z]\s?\d[A-Z]\d)"
_CITY_TAIL = rf"(?:[,\n]\s*{_CITY}(?=[,.;)\n]|\s+(?:and|or|is|was|to|in|for)\b|$))"
_STREET = (
    rf"\b\d{{1,6}}[A-Za-z]?(?:-\d{{1,6}})?[ \t]+"
    rf"(?:(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)\.?[ \t]+)?"
    rf"{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{0,3}}[ \t]+{_SUFFIX}"
    rf"(?:[ \t]+(?:N|S|E|W|NE|NW|SE|SW)\b\.?)?"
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

# --- Names -------------------------------------------------------------------
# Names after a cue word ("Dear", "Attn:", "Signed by", "Sincerely,") are found
# by pattern; NER models often miss them in formal letters and forms.
_TITLE = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Sir|Dame|Rev|Hon)\.?"
_NAME_TOKEN = (
    r"(?:(?:Mc|Mac|O'|D'|De|Di|La|Le|Van|Von)?[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)*(?![A-Za-z])"
    r"|[A-Z]\.)"
)
_FULL_NAME = rf"(?:{_TITLE}\s+)?{_NAME_TOKEN}(?:[ \t]+{_NAME_TOKEN}){{0,3}}"
_NAME_CUE = re.compile(
    r"(?:\b(?:Dear|Attn\.?:?|Attention:?|(?<![A-Za-z] )(?<![A-Za-z])(?:Name|Full name):|Customer:|Client:|Borrower:|"
    r"Co-borrower:|Applicant:|Account holder:|Cardholder:|Beneficiary:|Payee:|Employee:|"
    r"Signed by|signed by|Prepared by|prepared by|Authorized by|authorized by|"
    r"Approved by|approved by|Submitted by|submitted by|Contact:|To:|From:|"
    r"[Mm]y name is|[Mm]y full name is)"
    r"|(?:Sincerely|Regards|Best regards|Kind regards|Respectfully|Thank you),?\s*\n)"
    rf"[ \t]*({_FULL_NAME})"
)
# "John A. Smith" / "JOHN A. SMITH": a middle initial between two name words is a
# strong signal on its own, and NER models often miss these, especially in capitals.
_INITIAL_NAME = re.compile(
    r"\b((?:[A-Z][a-z]+|[A-Z]{2,})[ \t]+[A-Z]\.[ \t]+(?:Mc|Mac|O')?(?:[A-Z][a-z]+|[A-Z]{2,}))\b"
)


def _load_first_names() -> frozenset[str]:
    from importlib import resources

    text = (resources.files("alias_deid") / "lexicons" / "first_names.txt").read_text("utf-8")
    words = " ".join(line for line in text.splitlines() if not line.startswith("#")).split()
    return frozenset(words)


FIRST_NAMES = _load_first_names()

# "Leah Kim", "PRIYA NGUYEN", "Omar al-Haddad": a known given name followed by one or
# two capitalised name words. Ranked below NER (10) so a model's span wins when
# both fire. Catches names NER misses in lists, labels and short lines.
_GIVEN_NAME = re.compile(  # lookahead: try every word as a start ("Contact Diego Ruiz")
    rf"\b(?=((?:[A-Z][a-z]+|[A-Z]{{2,}})(?:[ \t]+(?:{_NAME_TOKEN}|[A-Z]{{3,}})){{1,2}})(?![\w']))"
)


def _given_name_ok(phrase: str) -> bool:
    """First word a known given name; no street types or state codes after it."""
    words = phrase.split()
    if words[0].title() not in FIRST_NAMES:
        return False
    rest = [w.rstrip(".") for w in words[1:]]
    return not any(w.title() in _SUFFIX_WORDS or w in _SUFFIX_WORDS for w in rest)


_HONORIFIC_BEFORE = re.compile(rf"(?:\b{_TITLE}[ \t]+)$")
_EXTEND_AFTER = re.compile(rf"^(?:[ \t]+{_NAME_TOKEN}){{1,2}}(?=[\s,.;:)!?'’]|$)")
_EXTEND_BEFORE = re.compile(rf"(?:(?<=[\s(\"])|^)(?:{_NAME_TOKEN}[ \t]+){{1,2}}$")
_SUFFIX_AFTER = re.compile(r"^,?[ \t]+(?:Jr|Sr|II|III|IV|PhD|MD|Esq|CPA)\b\.?")
# Words that show a capitalised phrase is not a person ("Dear Customer",
# "To: The Board", "From: Acme Bank").
_NOT_NAME_WORDS = {
    "Dear",
    "Hello",
    "Hi",
    "Contact",
    "Attn",
    "Attention",
    "Borrower",
    "Applicant",
    "Name",
    "Signed",
    "Sincerely",
    "Regards",
    "Thanks",
    "Please",
    "Note",
    "Re",
    "Subject",
    "Date",
    "Amount",
    "Total",
    "Payment",
    "Invoice",
    "Loan",
    "Card",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
    "January",
    "February",
    "March",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
    "The",
    "This",
    "That",
    "On",
    "In",
    "At",
    "For",
    "From",
    "To",
    "And",
    "Or",
    "But",
    "We",
    "Our",
    "Your",
    "All",
    "Valued",
    "Customer",
    "Customers",
    "Client",
    "Clients",
    "Sir",
    "Madam",
    "Team",
    "Board",
    "Committee",
    "Department",
    "Support",
    "Service",
    "Services",
    "Manager",
    "Officer",
    "Member",
    "Members",
    "Holder",
    "Inc",
    "LLC",
    "Ltd",
    "Corp",
    "Company",
    "Bank",
    "Group",
    "Street",
    "Account",
    "Finance",
    "Financial",
    "Credit",
    "Union",
    "Fund",
    "Trust",
    "Partners",
    "Holdings",
    "Capital",
    "Insurance",
}


def _sentence_start(text: str, i: int) -> bool:
    """True when position i starts a sentence, where any word is capitalised."""
    before = text[:i].rstrip(" \t")
    return not before or before[-1] in ".!?:\n"


def _looks_like_name(phrase: str) -> bool:
    words = [w.rstrip(".,") for w in phrase.split()]
    return bool(words) and not any(
        w in _NOT_NAME_WORDS or w.title() in _NOT_NAME_WORDS for w in words
    )


def expand_name(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen a person span to a leading title, middle initials and suffixes.

    "Mr. John A. Smith Jr." is one name; a model that tags only "John" would
    otherwise leave most of it visible.
    """
    m = _EXTEND_BEFORE.search(text[max(0, start - 30) : start])
    if m and _looks_like_name(m.group()) and not _sentence_start(text, start - len(m.group())):
        start -= len(m.group())
    m = _HONORIFIC_BEFORE.search(text[max(0, start - 8) : start])
    if m:
        start -= len(m.group())
    m = _EXTEND_AFTER.match(text[end : end + 40])
    if m and _looks_like_name(m.group()):
        end += len(m.group())
    m = _SUFFIX_AFTER.match(text[end : end + 8])
    if m:
        end += len(m.group())
    elif re.search(r"\b(?:Jr|Sr)$", text[start:end]) and text[end : end + 1] == ".":
        end += 1  # "James O'Neil Jr." where the name tokens already took "Jr"
    return start, end


_PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    ("PERSON", _NAME_CUE, 15),
    ("PERSON", _INITIAL_NAME, 12),
    ("PERSON", _GIVEN_NAME, 9),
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
                if kind in ("ACCOUNT", "PERSON"):
                    s, e = m.start(1), m.end(1)
                    if kind == "PERSON":
                        if not _looks_like_name(text[s:e]):
                            continue
                        if pattern is _GIVEN_NAME and not _given_name_ok(text[s:e]):
                            continue
                        s, e = expand_name(text, s, e)
                    spans.append(Span(s, e, kind, prio))
                elif kind == "ADDRESS":
                    end = m.start() + len(m.group().rstrip(".,; \n"))
                    spans.append(Span(m.start(), end, kind, prio))
                else:
                    spans.append(Span(m.start(), m.end(), kind, prio))
        from .structured import StructuredDetector  # local import: structured uses Span

        spans.extend(StructuredDetector().detect(text))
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
        spans = []
        for r in results:
            if r.score < self._threshold:
                continue
            s, e = (r.start, r.end)
            if r.entity_type == "PERSON":
                s, e = expand_name(text, s, e)
            spans.append(Span(s, e, r.entity_type, 10))
        return spans


class TrainedNerDetector:
    """A spaCy model trained on the Gretel train split (see train.py).

    Emits PERSON and ADDRESS spans. Ranked just above Presidio (10): it was
    trained for exactly these labels in financial documents.
    """

    def __init__(self, model_path: str | None = None) -> None:
        import os

        try:
            import spacy
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("install the train extra: pip install 'alias-deid[train]'") from exc
        path = model_path or os.environ.get("ALIAS_DEID_NER_MODEL")
        if not path:
            raise RuntimeError("set ALIAS_DEID_NER_MODEL to a trained model directory")
        self._nlp = spacy.load(path)

    def detect(self, text: str) -> list[Span]:
        spans = []
        for ent in self._nlp(text).ents:
            s, e = ent.start_char, ent.end_char
            if ent.label_ == "PERSON":
                s, e = expand_name(text, s, e)
            spans.append(Span(s, e, ent.label_, 11))
        return spans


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
