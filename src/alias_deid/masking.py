"""Deterministic, reversible masking with AES-SIV.

Why AES-SIV:
- Deterministic: the same value in the same domain always gives the same
  alias, so masked data can still be joined and de-duplicated (BRD BR-05).
- Reversible: an approved reviewer can recover the original (BRD BR-09).
- Authenticated: a tampered alias fails to decrypt instead of returning junk.

Alias format:  al1.<key id>.<base64url ciphertext>

The domain (for example "borrower_name") is bound in as associated data, so
an alias from one domain cannot be decrypted as another, and the same text in
two different domains gets two different aliases.
"""

from __future__ import annotations

import base64
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESSIV

from .keys import KeyRing

PREFIX = "al1"
_ALIAS_RE = re.compile(r"^al1\.([A-Za-z0-9]+)\.([A-Za-z0-9_-]+)$")
_SPACES = re.compile(r"\s+")


class AliasError(Exception):
    """Raised when an alias cannot be unmasked."""


def normalize(value: str) -> str:
    """Make equal values look equal before masking: trim, collapse spaces, upper-case.

    'Acme  Corp ' and 'ACME CORP' must get the same alias, or joins break.
    """
    return _SPACES.sub(" ", value).strip().upper()


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def is_alias(value: str) -> bool:
    return bool(_ALIAS_RE.match(value))


class Masker:
    def __init__(self, keyring: KeyRing) -> None:
        self._keyring = keyring
        self._ciphers = {kid: AESSIV(key) for kid, key in keyring.keys.items()}

    @property
    def active_key_id(self) -> str:
        return self._keyring.active_id

    def mask(self, value: str, domain: str) -> str:
        """Return the alias for a value. Empty values stay empty."""
        clean = normalize(value)
        if not clean:
            return ""
        kid = self._keyring.active_id
        ct = self._ciphers[kid].encrypt(clean.encode("utf-8"), [domain.encode("utf-8")])
        return f"{PREFIX}.{kid}.{_b64e(ct)}"

    def unmask(self, alias: str, domain: str) -> str:
        """Recover the normalised original value from an alias."""
        m = _ALIAS_RE.match(alias)
        if not m:
            raise AliasError("not an alias")
        kid, body = m.groups()
        cipher = self._ciphers.get(kid)
        if cipher is None:
            raise AliasError(f"key {kid!r} is not in the key ring")
        try:
            return cipher.decrypt(_b64d(body), [domain.encode("utf-8")]).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise AliasError("alias is invalid, tampered with, or from another domain") from exc
