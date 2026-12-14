"""Language-model catalogs: the committed files pass their rules, the rules refuse what they must, and documents
billed by a catalog activity stay coherent (concepts, issuer name, postcode, payment terms); plus the scan's
saturated paper."""

import random

import numpy as np
import pytest
import yaml
from faker import Faker

from invoice_vlm.gen import catalogs, distributions
from invoice_vlm.gen.catalog_llm import _payment_term
from invoice_vlm.gen.catalogs import (
    ACTIVITIES,
    CATALOG_DIR,
    brand_hash,
    has_brand,
    load_catalog,
    validate_concept,
    validate_name,
    validate_text,
)
from invoice_vlm.gen.degrade import _scan
from invoice_vlm.gen.distributions import Profile
from invoice_vlm.gen.geography import _provinces, build_locality
from invoice_vlm.gen.layout import _coherent_terms
from invoice_vlm.gen.semantic import QUANTITY_KINDS, load_sectors, sample_document

built = pytest.mark.skipif(
    not (CATALOG_DIR / "activities.yaml").exists(), reason="catalog_llm has not built the catalogs yet"
)
FIXTURE_ACTIVITIES = {
    "ferreteria": {
        "sector": "comercio_minorista",
        "concepts": [[f"Tornillo cabeza plana {n} mm", 0.1, 0.9, 21, "units_big", 2] for n in (3, 4, 5, 6, 8)],
        "legal_names": ["Herrajes Quintanilla Moral", "Tornillería Oyarbide Lasa", "Ferrallas del Ebrillo"],
        "brands": ["Clavo Fino Zuera", "La Arandela Azul"],
    },
    "asesoria": {
        "sector": "profesional",
        "concepts": [[f"Cuota de asesoría fiscal, trimestre {n}", 60.0, 240.0, 21, "one", 2] for n in (1, 2, 3, 4)],
        "legal_names": ["Gestiones Ribera del Duero", "Asesores Almagro y Peña"],
        "brands": ["Cuentas Claras"],
    },
}


@pytest.fixture
def vetoed_brand(monkeypatch):
    monkeypatch.setattr(catalogs, "BRAND_HASHES", catalogs.BRAND_HASHES | {brand_hash("marca vetada")})


@pytest.fixture
def fixture_catalog(tmp_path, monkeypatch):
    (tmp_path / "activities.yaml").write_text(yaml.safe_dump(FIXTURE_ACTIVITIES, allow_unicode=True), "utf-8")
    monkeypatch.setattr(catalogs, "CATALOG_DIR", tmp_path)
    load_catalog.cache_clear()
    yield FIXTURE_ACTIVITIES
    load_catalog.cache_clear()


@built
def test_committed_activity_catalog_passes_its_rules():
    activities = load_catalog("activities")
    assert set(activities) == set(ACTIVITIES)
    sectors = load_sectors()
    legal_seen = set()
    for name, entry in activities.items():
        assert entry["sector"] == ACTIVITIES[name][0] and entry["sector"] in sectors
        assert len(entry["concepts"]) >= 40 and len(entry["legal_names"]) >= 25 and len(entry["brands"]) >= 10
        for concept in entry["concepts"]:
            assert validate_concept(list(concept), QUANTITY_KINDS) == concept
        descriptions = [c[0].casefold() for c in entry["concepts"]]
        assert len(descriptions) == len(set(descriptions))
        for legal in entry["legal_names"]:
            assert validate_name(legal) == legal and legal.casefold() not in legal_seen
            legal_seen.add(legal.casefold())
        assert all(validate_name(b) == b for b in entry["brands"])


@built
def test_committed_footer_and_street_catalogs_pass_their_rules():
    footers = load_catalog("footers")
    assert all(_payment_term(t) == t for t in footers["payment_terms"])
    assert all(validate_text(t) == t for key, texts in footers.items() if key != "payment_terms" for t in texts)
    streets = load_catalog("streets")
    assert len(streets["street_names"]) >= 100 and len(streets["industrial_estates"]) >= 30
    assert not any(has_brand(s) or any(ch.isdigit() for ch in s) for v in streets.values() for s in v)


@pytest.mark.parametrize(
    "concept",
    [
        ["Té", 1.2, 2.0, 21, "unit"],  # too short
        ["Café con leche", 1.2, 2.0, 7, "unit"],  # no such VAT rate
        ["Café con leche", 1.2, 2.0, 10, "cups"],  # unknown quantity kind
        ["Café con leche", 2.0, 1.2, 10, "unit"],  # inverted range
        ["Café con leche", 1.0, 99.0, 10, "unit"],  # implausible spread
        ["Refresco Marca Vetada 33 cl", 1.2, 2.0, 10, "unit"],  # a brand on the list
    ],
)
def test_validate_concept_refuses_malformed_entries(concept, vetoed_brand):
    with pytest.raises(ValueError):
        validate_concept(concept, QUANTITY_KINDS)


def test_validate_name_strips_the_legal_form_and_refuses_brands(vetoed_brand):
    assert validate_name("Talleres Ruiz Hermanos, S.L.") == "Talleres Ruiz Hermanos"
    assert validate_name("Suministros del Jarama S.A.U.") == "Suministros del Jarama"
    with pytest.raises(ValueError):
        validate_name("Marca Vetada Norte")
    with pytest.raises(ValueError):
        validate_name("www.ferreteria.es")


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Pago a 45 días fecha factura. Indiquen el número de factura en el pago.", True),
        ("Rogamos indiquen el número de factura al efectuar el pago.", True),
        ("Pago mediante transferencia a la cuenta indicada.", False),  # names a payment method
        ("El importe deberá abonarse en un plazo de 30 días.", False),  # a period the layout cannot rewrite
        ("Vencimiento a treinta días desde la emisión de la factura.", False),
    ],
)
def test_payment_terms_name_no_method_and_only_rewritable_periods(text, ok):
    if ok:
        assert _payment_term(text) == text
    else:
        with pytest.raises(ValueError):
            _payment_term(text)


@built
def test_catalog_payment_periods_follow_the_due_date():
    terms = [t for t in load_catalog("footers")["payment_terms"] if "Pago a" in t]
    for text in terms:
        assert "Pago a 60 días" in _coherent_terms(text, 60) or _coherent_terms(text, 60) == text


def _docs(probabilities: dict, n: int):
    distributions.use_profile(Profile(probabilities=probabilities))
    fake = Faker("es_ES")
    try:
        for seed in range(n):
            fake.seed_instance(seed)
            yield sample_document(random.Random(seed), fake)
    finally:
        distributions.use_profile(Profile())


def test_activity_documents_bill_their_activity_and_carry_its_names(fixture_catalog):
    activities = fixture_catalog
    seen = 0
    for doc in _docs({"catalog_activity": 1.0, "no_factura": 0.0, "foreign_currency": 0.0}, 300):
        if doc.activity is None:
            assert doc.sector not in {e["sector"] for e in activities.values()}
            continue
        entry = activities[doc.activity]
        assert entry["sector"] == doc.sector
        own = {c[0] for c in entry["concepts"]}
        if doc.document_type != "rectificativa":
            assert all(any(line.description.startswith(o) for o in own) for line in doc.lines), doc.activity
        if doc.supplier.is_company:
            assert any(doc.supplier.name.casefold().startswith(n.casefold()) for n in entry["legal_names"])
        seen += 1
    assert seen > 30


def test_postcode_agrees_with_the_province():
    codes = {p["name"]: p["code"] for p in _provinces()}
    rng = random.Random(0)
    for _ in range(500):
        place = build_locality(rng)
        assert place.postcode[:2] == codes[place.province] and len(place.postcode) == 5


def test_saturated_scan_keeps_the_paper_pure_white():
    distributions.use_profile(Profile(probabilities={"scan_saturated_paper": 1.0, "scan_paper_texture": 0.0}))
    try:
        page = np.full((300, 200, 3), 255, np.uint8)
        page[20:30, 20:180] = page[270:280, 20:180] = 0  # ink at the top and bottom of the content box
        for seed in range(8):
            img, p = _scan(page, np.random.default_rng(seed), False, False, (20, 20, 180, 280), 20.0)
            inner = img[70:230, 50:150]  # blank paper inside the content box, clear of the skew's edges
            assert int((inner.min(axis=2) < 255).sum()) <= 9 * p["specks"], (seed, p)
    finally:
        distributions.use_profile(Profile())
