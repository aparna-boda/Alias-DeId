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
_PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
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
