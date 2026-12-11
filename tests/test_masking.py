import pytest

from alias_deid.keys import KeyRing, KeyRingError
from alias_deid.masking import AliasError, Masker, is_alias

from .conftest import K1, K2


def test_same_value_same_alias(masker):
    assert masker.mask("Maria Alvarez", "borrower_name") == masker.mask(
        "Maria Alvarez", "borrower_name"
    )


def test_normalisation_keeps_joins_working(masker):
    assert masker.mask("  maria   alvarez ", "borrower_name") == masker.mask(
        "MARIA ALVAREZ", "borrower_name"
    )


def test_different_values_different_aliases(masker):
    assert masker.mask("Maria Alvarez", "n") != masker.mask("Maria Alvarex", "n")


def test_domain_separation(masker):
    a = masker.mask("12 Main St", "street_address")
    b = masker.mask("12 Main St", "borrower_name")
    assert a != b
    with pytest.raises(AliasError):
        masker.unmask(a, "borrower_name")


def test_round_trip(masker):
    alias = masker.mask("Maria Alvarez", "borrower_name")
    assert is_alias(alias)
    assert "MARIA" not in alias.upper()
    assert masker.unmask(alias, "borrower_name") == "MARIA ALVAREZ"


def test_empty_stays_empty(masker):
    assert masker.mask("   ", "n") == ""


def test_tampered_alias_rejected(masker):
    alias = masker.mask("Maria Alvarez", "n")
    tampered = alias[:-2] + ("AA" if not alias.endswith("AA") else "BB")
    with pytest.raises(AliasError):
        masker.unmask(tampered, "n")


def test_key_rotation_old_aliases_still_unmask():
    old = Masker(KeyRing.from_spec(f"k1:{K1}"))
    alias_old = old.mask("Maria Alvarez", "n")

    rotated = Masker(KeyRing.from_spec(f"k1:{K1},k2:{K2}", active_id="k2"))
    alias_new = rotated.mask("Maria Alvarez", "n")

    assert alias_new.startswith("al1.k2.")
    assert alias_new != alias_old  # rotation changes aliases: BRD conflict C-01
    assert rotated.unmask(alias_old, "n") == "MARIA ALVAREZ"


def test_unknown_key_id(masker):
    other = Masker(KeyRing.from_spec(f"k9:{K2}"))
    with pytest.raises(AliasError):
        masker.unmask(other.mask("x", "n"), "n")


def test_bad_keys():
    with pytest.raises(KeyRingError):
        KeyRing.from_spec("k1:short")
    with pytest.raises(KeyRingError):
        KeyRing.from_spec(f"k1:{K1}", active_id="k2")
