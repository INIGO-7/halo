"""Check digits of the synthetic NIF/NIE/CIF and EU VAT numbers (host test: uv run ... pytest invoice_vlm/tests)."""

import random

import pytest

from invoice_vlm.gen.tax_ids import (
    CIF_ORG_LETTERS,
    EU_VAT_COUNTRIES,
    build_cif,
    build_dni,
    build_eu_vat,
    build_nie,
    is_valid_eu_vat,
    is_valid_nif,
)

# Published reference identifiers whose check digits are known to be right.
VALID_NIFS = ("12345678Z", "00000000T", "X1234567L", "Y1234567X", "B12345674", "A58818501", "Q2826000H")
VALID_EU_VATS = ("DE136695976", "PT501964843", "IT00743110157", "FR40303265045")


@pytest.mark.parametrize("value", VALID_NIFS)
def test_reference_nifs_validate(value):
    assert is_valid_nif(value)


@pytest.mark.parametrize("value", VALID_EU_VATS)
def test_reference_eu_vats_validate(value):
    assert is_valid_eu_vat(value)


def _corrupt_last(value: str) -> str:
    last = value[-1]
    replacement = (
        "0123456789"[("0123456789".index(last) + 1) % 10] if last.isdigit() else ("A" if last != "A" else "B")
    )
    return value[:-1] + replacement


@pytest.mark.parametrize("value", VALID_NIFS + VALID_EU_VATS)
def test_wrong_check_character_is_refused(value):
    validate = is_valid_eu_vat if value in VALID_EU_VATS else is_valid_nif
    assert not validate(_corrupt_last(value))


def test_generated_spanish_ids_carry_valid_check_digits():
    rng = random.Random(0)
    for _ in range(2000):
        assert is_valid_nif(build_dni(rng))
        assert is_valid_nif(build_nie(rng))
        assert is_valid_nif(build_cif(rng, rng.choice(CIF_ORG_LETTERS)))


def test_cif_control_kind_follows_organization_letter():
    rng = random.Random(1)
    for _ in range(200):
        assert build_cif(rng, "A")[-1].isdigit()
        assert build_cif(rng, "Q")[-1].isalpha()


@pytest.mark.parametrize("country", EU_VAT_COUNTRIES)
def test_generated_eu_vats_carry_valid_check_digits(country):
    rng = random.Random(2)
    for _ in range(500):
        value = build_eu_vat(rng, country)
        assert value.startswith(country) and is_valid_eu_vat(value)
