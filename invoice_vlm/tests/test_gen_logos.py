"""Synthetic logos: well-formed self-contained SVG, reproducible per seed, varied across seeds, and never carrying
the company name as text."""

import random
import xml.etree.ElementTree as ET

import pytest

from invoice_vlm.gen.logos import MAX_WORD_CHARS, _strip_legal_form, build_logo

SVG = "{http://www.w3.org/2000/svg}"
NAMES = (
    "Gasolineras del Duero S.L.",
    "Restauración Ribera Hnos., S.L.",
    "Asesoría Martín & Asociados S.L.P",
    "Reformas Hermanos Gil C.B.",
    "Ferretería Central S.L.U.",
    "Academia Nova S.Coop.",
    "Nubix S.A.",
    "Comercial Alimentaria del Campo S.L.N.E",
    "Clínica Dental Sonrisa S.C.P",
    "Transportes López S.Com.",
    "AGRÍCOLA LOS OLIVOS S.A.T.",
)


def _texts(root: ET.Element) -> list[str]:
    return ["".join(el.itertext()) for el in root.iter(f"{SVG}text")]


@pytest.mark.parametrize(
    ("name", "stripped"),
    [
        ("Gasolineras del Duero S.L.", "Gasolineras del Duero"),
        ("Restauración Ribera Hnos., S.L.", "Restauración Ribera Hnos."),
        ("Ferretería Central S.L.U.", "Ferretería Central"),
        ("Academia Nova S.Coop.", "Academia Nova"),
        ("Clínica Dental Sonrisa S.C.P", "Clínica Dental Sonrisa"),
        ("Transportes López S.Com.", "Transportes López"),
        ("Comercial del Campo S.L.N.E", "Comercial del Campo"),
        ("AGRÍCOLA LOS OLIVOS S.A.T.", "AGRÍCOLA LOS OLIVOS"),
        ("Reformas Gil C.B.", "Reformas Gil"),
        ("Talleres Sur SL", "Talleres Sur"),
        ("Asesoría Martín & Asociados S.L.P", "Asesoría Martín & Asociados"),
    ],
)
def test_legal_form_is_stripped(name, stripped):
    assert _strip_legal_form(name) == stripped


@pytest.mark.parametrize("seed", range(300))
def test_svg_is_self_contained_and_hides_the_name(seed):
    name = NAMES[seed % len(NAMES)]
    svg = build_logo(random.Random(seed), name)
    root = ET.fromstring(svg)
    assert root.tag == f"{SVG}svg"
    assert float(root.get("width")) > 0 and float(root.get("height")) > 0
    assert not any(el.tag.endswith(("image", "use", "style", "script")) for el in root.iter())
    assert "href" not in svg and "url(" not in svg
    stripped = _strip_legal_form(name)
    for text in _texts(root):
        assert 0 < len(text) <= MAX_WORD_CHARS
        assert stripped.casefold() not in text.casefold()
    assert name not in svg


def test_reproducible_and_varied():
    assert build_logo(random.Random(5), NAMES[0]) == build_logo(random.Random(5), NAMES[0])
    logos = [build_logo(random.Random(seed), NAMES[seed % len(NAMES)]) for seed in range(200)]
    assert len(set(logos)) >= 195
    styles = {ET.fromstring(svg).get("class").split()[1] for svg in logos}
    assert len(styles) >= 8, styles
    textless_or_monogram = sum(all(len(t) <= 3 for t in _texts(ET.fromstring(svg))) for svg in logos)
    assert textless_or_monogram >= len(logos) / 2


def test_accent_pins_the_main_colour():
    hits = sum("#0a7d3c" in build_logo(random.Random(seed), NAMES[0], accent="#0a7d3c") for seed in range(100))
    assert hits >= 80
