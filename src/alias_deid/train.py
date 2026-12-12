"""Train a small spaCy NER model for names and street addresses (BR-08).

Rules and Presidio's general-purpose model plateaued at about 85% name recall
on prose. This trains a model on the labelled *train* split of the Gretel
synthetic finance PII dataset; the benchmark scores it on the *test* split,
which training never sees.

- Labels: PERSON (Gretel name, first_name, last_name) and ADDRESS
  (street_address). Other labels are left unannotated.
- English documents only, template placeholders like "[Party Name]" skipped.
- A dev set for spaCy's own evaluation is carved from the train split.
- The model is a CPU-friendly CNN ("efficiency" config, no word vectors), so it
  trains on a standard CI runner and stays a few MB.

Needs the `train` extra: pip install 'alias-deid[train]'.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

LABEL_MAP = {
    "name": "PERSON",
    "first_name": "PERSON",
    "last_name": "PERSON",
    "street_address": "ADDRESS",
}
_PLACEHOLDER = re.compile(r"^\s*\[[^\[\]]{1,60}\]\s*$")


def _spacy():
    try:
        import spacy
        from spacy.tokens import DocBin
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("install the train extra: pip install 'alias-deid[train]'") from exc
    return spacy, DocBin


def _trim(doc, span, label):
    """Drop whitespace and punctuation tokens at the edges of a span.

    spaCy cannot train on entities that start or end with them (error E024);
    labelled spans sometimes include a trailing newline or comma. A trailing
    full stop is part of the token for abbreviations such as "St." and stays.
    """
    start, end = span.start, span.end
    while start < end and (doc[start].is_space or doc[start].is_punct):
        start += 1
    while start < end and (doc[end - 1].is_space or doc[end - 1].is_punct):
        end -= 1
    if start >= end:
        return None
    return doc.char_span(doc[start].idx, doc[end - 1].idx + len(doc[end - 1]), label=label)


def to_docs(records: Iterable, nlp) -> tuple[list, Counter[str]]:
    """Convert benchmark Records to spaCy Docs with entity spans.

    Returns the docs and counts of kept and dropped spans, so the conversion
    is visible in logs (counts only, never text).
    """
    stats: Counter[str] = Counter()
    docs = []
    for rec in records:
        doc = nlp.make_doc(rec.text)
        ents, taken = [], set()
        for g in sorted(rec.spans, key=lambda s: (s.start, -s.end)):
            label = LABEL_MAP.get(g.label)
            if not label:
                continue
            if _PLACEHOLDER.match(rec.text[g.start : g.end]):
                stats["skipped_placeholder"] += 1
                continue
            span = doc.char_span(g.start, g.end, label=label, alignment_mode="expand")
            span = _trim(doc, span, label) if span is not None else None
            if span is None:
                stats["skipped_unaligned"] += 1
                continue
            tokens = set(range(span.start, span.end))
            if tokens & taken:
                stats["skipped_overlap"] += 1
                continue
            taken |= tokens
            ents.append(span)
            stats[f"kept_{label}"] += 1
        doc.ents = sorted(ents, key=lambda s: s.start)
        docs.append(doc)
    stats["documents"] = len(docs)
    return docs, stats


def write_docbins(
    records: Iterable, out_dir: Path, dev_fraction: float = 0.1, seed: int = 13
) -> tuple[Path, Path, Counter[str]]:
    spacy, DocBin = _spacy()
    nlp = spacy.blank("en")
    docs, stats = to_docs(records, nlp)
    random.Random(seed).shuffle(docs)
    n_dev = max(1, int(len(docs) * dev_fraction))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    train_path, dev_path = out_dir / "train.spacy", out_dir / "dev.spacy"
    DocBin(docs=docs[n_dev:]).to_disk(train_path)
    DocBin(docs=docs[:n_dev]).to_disk(dev_path)
    stats["train_docs"], stats["dev_docs"] = len(docs) - n_dev, n_dev
    return train_path, dev_path, stats


def write_config(path: Path, max_epochs: int = 3, max_steps: int = 0, patience: int = 2000) -> Path:
    """A CPU 'efficiency' NER config without word vectors."""
    from spacy.cli.init_config import init_config

    config = init_config(lang="en", pipeline=["ner"], optimize="efficiency", gpu=False)
    config["paths"]["vectors"] = None
    config["initialize"]["vectors"] = None
    if "include_static_vectors" in config["components"]["ner"]["model"]["tok2vec"]:
        config["components"]["ner"]["model"]["tok2vec"]["include_static_vectors"] = False
    config["training"]["max_epochs"] = max_epochs
    config["training"]["max_steps"] = max_steps
    config["training"]["eval_frequency"] = 500
    config["training"]["patience"] = patience
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    config.to_disk(path)
    return path


def train(
    records: Iterable,
    out_dir: Path,
    max_epochs: int = 3,
    max_steps: int = 0,
    patience: int = 2000,
) -> tuple[Path, Counter[str]]:
    """Convert, configure and train. Returns the path of the best model."""
    from spacy.cli.train import train as spacy_train

    out_dir = Path(out_dir)
    train_path, dev_path, stats = write_docbins(records, out_dir / "corpus")
    config_path = write_config(
        out_dir / "config.cfg", max_epochs=max_epochs, max_steps=max_steps, patience=patience
    )
    spacy_train(
        config_path,
        output_path=out_dir / "model",
        overrides={"paths.train": str(train_path), "paths.dev": str(dev_path)},
    )
    return out_dir / "model" / "model-best", stats


def sample(records: Sequence, limit: int | None, seed: int = 13) -> list:
    records = list(records)
    if limit and len(records) > limit:
        records = random.Random(seed).sample(records, limit)
    return records
