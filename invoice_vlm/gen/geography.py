"""Coherent Spanish addresses and contact details: a municipality with its province's postcode prefix and landline
prefix (geography.yaml), common street types, and phones and e-mails in the forms real documents print."""

import random
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml
from faker import Faker

from invoice_vlm.gen.catalogs import load_catalog

GEOGRAPHY_PATH = Path(__file__).with_name("geography.yaml")
STREET_TYPES = {
    "Calle": 40, "C/": 18, "Avenida": 9, "Avda.": 6, "Plaza": 5, "Pza.": 1, "Paseo": 4, "Camino": 2,
    "Carretera": 2, "Ronda": 2, "Travesía": 1,
}  # fmt: skip
STREET_NAMES = (
    "Mayor", "Real", "Nueva", "del Carmen", "de la Constitución", "San Francisco", "del Sol", "de la Iglesia",
    "Doctor Fleming", "Gran Vía", "Colón", "Cervantes", "de España", "San Antonio", "de Andalucía", "del Mar",
    "de la Paz", "Ramón y Cajal", "Juan Carlos I", "de los Olivos", "del Río", "Santa Ana", "de la Estación",
    "San José", "del Pilar", "de Castilla", "Blas Infante", "de Galicia", "Severo Ochoa", "Libertad",
)  # fmt: skip
STREET_PERSON_TITLES = ("", "", "Doctor ", "Pintor ", "Maestro ", "Escritor ", "Músico ", "Alcalde ")
INDUSTRIAL_ESTATES = ("Los Llanos", "El Prado", "La Estación", "San Isidro", "Las Arenas", "El Olivar", "La Vega")
FLOOR_SUFFIXES = ("", "", "", ", bajo", ", 1º", ", 2º B", ", 3º izda.", ", local 2", ", 1º A", ", entlo.")
PERSON_DOMAIN_WORDS = ("asesores", "servicios", "estudio", "consulting", "abogados", "reformas", "taller", "")
EMAIL_TLDS = {"es": 6, "com": 4, "net": 1, "eu": 0.5}
DOMAIN_STOPWORDS = frozenset(
    (
        "sl",
        "slu",
        "sa",
        "sau",
        "coop",
        "scp",
        "com",
        "sat",
        "cb",
        "slne",
        "de",
        "del",
        "la",
        "las",
        "los",
        "el",
        "hnos",
    )
)


@dataclass(frozen=True)
class Locality:
    town: str
    province: str
    postcode: str
    phone_prefix: str


@cache
def _provinces() -> list[dict]:
    return yaml.safe_load(GEOGRAPHY_PATH.read_text(encoding="utf-8"))


def _weighted(rng: random.Random, weights: dict[str, float]) -> str:
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def build_locality(rng: random.Random) -> Locality:
    """A municipality weighted by province size; the capital gets a ``PP0xx`` postcode, other towns ``PP1xx``+."""
    provinces = _provinces()
    province = rng.choices(provinces, weights=[p["weight"] for p in provinces])[0]
    index = 0 if rng.random() < 0.5 else rng.randrange(len(province["towns"]))
    district = rng.randint(1, 80) if index == 0 else rng.randint(100 * min(index, 8), 100 * min(index, 8) + 99)
    return Locality(province["towns"][index], province["name"], f"{province['code']}{district:03d}", province["phone"])


@cache
def _street_names() -> tuple[str, ...]:
    return STREET_NAMES + tuple(load_catalog("streets").get("street_names", ()))


@cache
def _industrial_estates() -> tuple[str, ...]:
    return INDUSTRIAL_ESTATES + tuple(load_catalog("streets").get("industrial_estates", ()))


def _street(rng: random.Random, fake: Faker) -> str:
    street_type = _weighted(rng, STREET_TYPES)
    if street_type in ("Camino", "Carretera", "Ronda", "Travesía") or rng.random() < 0.6:
        return f"{street_type} {rng.choice(_street_names())}"
    return f"{street_type} {rng.choice(STREET_PERSON_TITLES)}{fake.first_name()} {fake.last_name()}"


def build_address(rng: random.Random, fake: Faker, place: Locality, company: bool) -> tuple[str, str]:
    """(street line, postcode and town line), in one of the layouts real letterheads use."""
    if company and rng.random() < 0.15:
        street = f"Pol. Ind. {rng.choice(_industrial_estates())}, {rng.choice(('Nave', 'Parcela', 'C/ A, nave'))} {rng.randint(1, 60)}"
    else:
        number = rng.randint(1, 180)
        separator = rng.choice((", ", " ", ", nº "))
        street = f"{_street(rng, fake)}{separator}{number}{rng.choice(FLOOR_SUFFIXES)}"
    capital = place.town == next(p for p in _provinces() if p["name"] == place.province)["towns"][0]
    town = place.town.upper() if rng.random() < 0.2 else place.town
    if capital and rng.random() < 0.6:
        city_line = f"{place.postcode} {town}"
    else:
        city_line = rng.choice((f"{place.postcode} {town} ({place.province})", f"{place.postcode} {town}, {place.province}",
                                f"{place.postcode} - {town} ({place.province})"))  # fmt: skip
    return street, city_line


def build_phone(rng: random.Random, place: Locality, mobile: bool) -> str:
    """A landline under the province's prefix or a mobile, grouped as Spanish documents print them."""
    if mobile:
        digits = f"6{rng.randrange(10**8):08d}"
        groups = (digits[:3], digits[3:6], digits[6:])
    else:
        digits = place.phone_prefix + f"{rng.randrange(10**9):09d}"[len(place.phone_prefix) :]
        groups = (digits[:3], digits[3:5], digits[5:7], digits[7:]) if len(place.phone_prefix) == 3 else (
            digits[:2], digits[2:5], digits[5:7], digits[7:])  # fmt: skip
    style = rng.random()
    if style < 0.55:
        text = " ".join(groups)
    elif style < 0.8:
        text = digits
    elif style < 0.92:
        text = ".".join(groups)
    else:
        text = "+34 " + " ".join(groups)
    return text


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", plain)


def _slug(text: str) -> str:
    words = [w for w in _words(text) if len(w) > 1 and w not in DOMAIN_STOPWORDS]
    return "".join(words[:3]) or "empresa"


def build_email(rng: random.Random, name: str, company: bool, domain_source: str | None = None) -> str | None:
    """A mailbox on a domain made from the business name (no shared free-mail domains); persons often have none."""
    if not company and rng.random() < 0.4:
        return None
    source = domain_source or name
    if not company and domain_source is None:
        source = f"{_words(name)[-2] if len(_words(name)) > 1 else name} {rng.choice(PERSON_DOMAIN_WORDS)}"
    domain = f"{_slug(source)}.{_weighted(rng, EMAIL_TLDS)}"
    if company:
        box = rng.choice(("info", "administracion", "facturacion", "contabilidad", "contacto", "pedidos", "oficina"))
    else:
        first, *rest = [w for w in _words(name) if w.isalpha()] or ["contacto"]
        box = rng.choice((first, f"{first}.{rest[0]}" if rest else first, f"{first[0]}{rest[0]}" if rest else first))
    return f"{box}@{domain}"
