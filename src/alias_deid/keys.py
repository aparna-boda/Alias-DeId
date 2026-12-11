"""Key ring for AES-SIV masking.

Each key has a short id. New aliases are always made with the active key, but
older keys stay in the ring so aliases made before a rotation can still be
unmasked (BRD conflict C-01, option B).

Keys come from the environment, never from the repo:

    ALIAS_DEID_KEYS="k2026:<base64>,k2027:<base64>"
    ALIAS_DEID_ACTIVE_KEY="k2027"

In production these would be read from a managed key service (AWS KMS,
GCP Cloud KMS) instead.
"""

from __future__ import annotations

import base64
import os
import secrets
from dataclasses import dataclass

KEY_BYTES = 64  # AES-256-SIV uses a 512-bit key (two 256-bit halves)


class KeyRingError(Exception):
    """Raised when keys are missing or malformed."""


def generate_key() -> str:
    """Return a new random key, base64-encoded."""
    return base64.b64encode(secrets.token_bytes(KEY_BYTES)).decode()


@dataclass(frozen=True)
class KeyRing:
    keys: dict[str, bytes]
    active_id: str

    def __post_init__(self) -> None:
        if self.active_id not in self.keys:
            raise KeyRingError(f"active key id {self.active_id!r} is not in the key ring")
        for kid, key in self.keys.items():
            if not kid.isalnum():
                raise KeyRingError(f"key id {kid!r} must be letters and digits only")
            if len(key) != KEY_BYTES:
                raise KeyRingError(f"key {kid!r} must be {KEY_BYTES} bytes")

    @property
    def active(self) -> bytes:
        return self.keys[self.active_id]

    @classmethod
    def from_spec(cls, spec: str, active_id: str | None = None) -> KeyRing:
        """Build from 'id:base64,id:base64'. The last key is active unless named."""
        keys: dict[str, bytes] = {}
        for part in filter(None, (p.strip() for p in spec.split(","))):
            kid, sep, b64 = part.partition(":")
            if not sep:
                raise KeyRingError("each key must look like 'id:base64'")
            try:
                keys[kid] = base64.b64decode(b64, validate=True)
            except ValueError as exc:
                raise KeyRingError(f"key {kid!r} is not valid base64") from exc
        if not keys:
            raise KeyRingError("no keys given")
        return cls(keys=keys, active_id=active_id or list(keys)[-1])

    @classmethod
    def from_env(cls) -> KeyRing:
        spec = os.environ.get("ALIAS_DEID_KEYS")
        if not spec:
            raise KeyRingError("ALIAS_DEID_KEYS is not set. Create one with: alias-deid keygen")
        return cls.from_spec(spec, os.environ.get("ALIAS_DEID_ACTIVE_KEY"))
