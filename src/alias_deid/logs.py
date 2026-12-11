"""Structured JSON logs that cannot carry personal data (BRD NFR-04).

Log calls pass an event name and fields. Only fields on an allow-list are
written; anything else is replaced with '<redacted>'. That way a careless
`log.info("row_failed", value=row["BorrowerName"])` cannot leak a name.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

SAFE_FIELDS = {
    "dataset",
    "file",
    "rows",
    "rows_in",
    "rows_out",
    "rows_quarantined",
    "duplicates_removed",
    "reasons",
    "counts",
    "columns_dropped",
    "unknown_columns",
    "key_id",
    "seconds",
    "status",
    "request_id",
    "record_id",
    "field",
    "requester",
    "approver",
}

_logger = logging.getLogger("alias_deid")


def setup(stream=sys.stderr, level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.handlers[:] = [handler]
    _logger.setLevel(level)
    _logger.propagate = False


def event(name: str, **fields) -> None:
    record = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "event": name}
    for k, v in fields.items():
        record[k] = v if k in SAFE_FIELDS else "<redacted>"
    _logger.info(json.dumps(record, default=str, sort_keys=False))
