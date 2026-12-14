"""Sector-coherent company names: a legal name ending in its legal form and an optional commercial name, drawn
from the per-sector patterns of ``trade_names.yaml``."""

import random
import re
import string
from functools import cache
from pathlib import Path

import yaml
from faker import Faker

TRADE_NAMES_PATH = Path(__file__).with_name("trade_names.yaml")
BRAND_ATTEMPTS = 8
INITIAL_LETTERS = "ABCDEFGJLMNPRSTV"  # letters that start common Spanish given names and surnames
# Spanish "y" becomes "e" before an /i/ sound: "Gil e Iglesias", but "y Hierro".
_Y_BEFORE_I = re.compile(r" y (?=(?:[IÍ]|H[iíIÍ])(?![aeoáéóAEO]))")


@cache
def load_trade_names() -> dict:
    with TRADE_NAMES_PATH.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _coined(rng: random.Random, catalog: dict) -> str:
    return rng.choice(catalog["coined"]["heads"]) + rng.choice(catalog["coined"]["tails"])


def _fill(rng: random.Random, fake: Faker, pattern: str, catalog: dict, sector: dict) -> str:
    values: dict[str, str] = {}
    for _, field, _, _ in string.Formatter().parse(pattern):
        if field is None or field in values:
            continue
        if field == "surname":
            values[field] = fake.last_name()
        elif field == "surname2":
            first = values.get("surname")
            values[field] = next((s for _ in range(5) if (s := fake.last_name()) != first), fake.last_name())
        elif field == "place":
            values[field] = rng.choice(catalog["places"] + sector.get("places", []))
        elif field == "noun":
            values[field] = rng.choice(sector["nouns"])
        elif field == "adj":
            values[field] = rng.choice(sector["adjectives"])
        elif field == "initials":
            values[field] = "".join(rng.choices(INITIAL_LETTERS, k=3))
        elif field == "coined":
            values[field] = _coined(rng, catalog)
        elif field == "km":
            values[field] = str(rng.randint(2, 480))
        else:
            raise KeyError(f"trade-name pattern {pattern!r} uses unknown field {{{field}}}; see trade_names.yaml")
    return _Y_BEFORE_I.sub(" e ", pattern.format(**values))


def with_legal_form(rng: random.Random, base: str) -> str:
    """``base`` followed by a legal form, in the case and punctuation styles real letterheads use."""
    catalog = load_trade_names()
    forms = catalog["legal_forms"]
    form = rng.choices(list(forms), weights=list(forms.values()))[0]
    if rng.random() < catalog["legal_upper_prob"]:
        base = base.upper()
    separator = ", " if rng.random() < catalog["legal_comma_prob"] else " "
    return f"{base}{separator}{form}"


def build_trade_name(rng: random.Random, sector: str, fake: Faker) -> tuple[str, str | None]:
    """(legal name, commercial name or None) of a company in ``sector``; the commercial name never equals the
    legal name. Raises KeyError for a sector with no patterns in trade_names.yaml."""
    catalog = load_trade_names()
    if sector not in catalog["sectors"]:
        raise KeyError(f"sector {sector!r} has no trade-name patterns; add it under sectors in trade_names.yaml")
    spec = catalog["sectors"][sector]
    base = _fill(rng, fake, rng.choice(spec["legal"]), catalog, spec)
    legal = with_legal_form(rng, base)
    if rng.random() >= spec["brand_prob"]:
        return legal, None
    for _ in range(BRAND_ATTEMPTS):
        brand = _fill(rng, fake, rng.choice(spec["brand"]), catalog, spec)
        if brand.casefold() != base.casefold():
            return legal, brand
    return legal, None
