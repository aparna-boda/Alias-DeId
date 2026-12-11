"""Load and validate a PII classification policy (TOML)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

ACTIONS = {"keep", "mask", "zip3", "drop", "scan_text"}
CLASSIFICATIONS = {"public", "internal", "quasi_identifier", "pii", "special_category"}


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class ColumnRule:
    name: str
    classification: str
    action: str
    domain: str | None = None
    note: str = ""


@dataclass(frozen=True)
class Policy:
    dataset: str
    record_id: str
    dedupe_key: str | None
    unknown_columns: str
    required: tuple[str, ...]
    columns: dict[str, ColumnRule] = field(default_factory=dict)

    def output_columns(self, input_columns: list[str]) -> list[str]:
        return [c for c in input_columns if c in self.columns and self.columns[c].action != "drop"]

    def unknown(self, input_columns: list[str]) -> list[str]:
        return [c for c in input_columns if c not in self.columns]


def _parse(data: dict) -> Policy:
    cols: dict[str, ColumnRule] = {}
    for name, spec in data.get("columns", {}).items():
        action = spec.get("action")
        cls = spec.get("classification")
        if action not in ACTIONS:
            raise PolicyError(f"{name}: unknown action {action!r}")
        if cls not in CLASSIFICATIONS:
            raise PolicyError(f"{name}: unknown classification {cls!r}")
        if action == "mask" and not spec.get("domain"):
            raise PolicyError(f"{name}: masked columns need a domain")
        if cls in {"pii", "special_category"} and action == "keep":
            raise PolicyError(f"{name}: {cls} data cannot be kept in clear")
        cols[name] = ColumnRule(name, cls, action, spec.get("domain"), spec.get("note", ""))

    unknown = data.get("unknown_columns", "drop")
    if unknown not in {"drop", "fail"}:
        raise PolicyError("unknown_columns must be 'drop' or 'fail'")
    record_id = data.get("record_id")
    if record_id not in cols:
        raise PolicyError("record_id must be one of the listed columns")
    required = tuple(data.get("required", ()))
    for r in required:
        if r not in cols:
            raise PolicyError(f"required column {r!r} is not listed")
    return Policy(
        dataset=data.get("dataset", "unnamed"),
        record_id=record_id,
        dedupe_key=data.get("dedupe_key"),
        unknown_columns=unknown,
        required=required,
        columns=cols,
    )


def load_policy(name_or_path: str) -> Policy:
    """Load a built-in policy by name ('ppp') or a TOML file by path."""
    path = Path(name_or_path)
    if path.suffix == ".toml" and path.exists():
        text = path.read_text(encoding="utf-8")
    else:
        try:
            text = (resources.files("alias_deid") / "policies" / f"{name_or_path}.toml").read_text(
                encoding="utf-8"
            )
        except FileNotFoundError as exc:
            raise PolicyError(f"no policy named {name_or_path!r}") from exc
    return _parse(tomllib.loads(text))
