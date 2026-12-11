import base64

import pytest

from alias_deid.keys import KeyRing
from alias_deid.masking import Masker

# Fixed test keys. Never use these for real data.
K1 = base64.b64encode(bytes(range(64))).decode()
K2 = base64.b64encode(bytes(range(64, 128))).decode()


@pytest.fixture
def keyring() -> KeyRing:
    return KeyRing.from_spec(f"k1:{K1}")


@pytest.fixture
def masker(keyring) -> Masker:
    return Masker(keyring)
