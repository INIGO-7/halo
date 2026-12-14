"""Sector trade names: every generator sector has patterns, draws are reproducible, legal names carry their legal
form and a commercial name is never the legal name again."""

import random

import pytest
import yaml
from faker import Faker

from invoice_vlm.gen.semantic import SECTORS_PATH
from invoice_vlm.gen.trade_names import build_trade_name, load_trade_names

SECTORS = sorted(yaml.safe_load(SECTORS_PATH.read_text(encoding="utf-8")))
LEGAL_FORMS = tuple(load_trade_names()["legal_forms"])
# Real chains and brands a generic pattern must never produce.
REAL_BRANDS = (
    "repsol",
    "cepsa",
    "galp",
    "mercadona",
    "carrefour",
    "eroski",
    "iberdrola",
    "endesa",
    "naturgy",
    "holded",
)


def _draws(seed: int, sector: str, n: int) -> list[tuple[str, str | None]]:
    rng = random.Random(seed)
    fake = Faker("es_ES")
    fake.seed_instance(seed)
    return [build_trade_name(rng, sector, fake) for _ in range(n)]


def test_every_generator_sector_has_patterns():
    assert set(SECTORS) <= set(load_trade_names()["sectors"])


@pytest.mark.parametrize("sector", SECTORS)
def test_draws_are_reproducible(sector):
    assert _draws(7, sector, 30) == _draws(7, sector, 30)
    assert _draws(7, sector, 30) != _draws(8, sector, 30)


@pytest.mark.parametrize("sector", SECTORS)
def test_legal_form_and_distinct_brand(sector):
    draws = _draws(3, sector, 300)
    for legal, brand in draws:
        assert legal.endswith(LEGAL_FORMS), legal
        assert "{" not in legal and (brand is None or "{" not in brand)
        if brand is not None:
            assert brand.casefold() not in {legal.casefold(), legal.rsplit(" ", 1)[0].rstrip(",").casefold()}
        assert not any(b in f"{legal} {brand}".lower() for b in REAL_BRANDS), (legal, brand)
    assert len({legal for legal, _ in draws}) > 100


def test_brand_share_overall():
    draws = [d for sector in SECTORS for d in _draws(11, sector, 200)]
    share = sum(brand is not None for _, brand in draws) / len(draws)
    assert 0.3 <= share <= 0.6


def test_unknown_sector_raises():
    with pytest.raises(KeyError, match="no trade-name patterns"):
        build_trade_name(random.Random(0), "astilleros", Faker("es_ES"))
