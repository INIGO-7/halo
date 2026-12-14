"""The business activities of the generator's language-model catalogs (``llm_catalogs/``): which sector each one
bills under, and the rules every catalog entry passes before it is written or loaded (shape, VAT rate, quantity
kind, price range, no real brand, no duplicate)."""

import hashlib
import re
from functools import cache
from pathlib import Path

import yaml

CATALOG_DIR = Path(__file__).with_name("llm_catalogs")
VAT_RATES = frozenset((0, 4, 10, 21))
PRICE_DECIMALS = frozenset((2, 3, 4))
MAX_PRICE = 250_000.0
MAX_PRICE_SPREAD = 60.0  # hi / lo of one concept
LEGAL_FORM_SUFFIX = re.compile(
    r",?\s*\b(S\.?\s?L\.?\s?U?\.?|S\.?\s?A\.?\s?U?\.?|S\.?\s?Coop\.?|C\.?\s?B\.?|S\.?\s?C\.?)\s*$", re.I
)
# Activity -> (sector of sectors.yaml whose fiscal profile it bills under, what the issuer does).
ACTIVITIES = {
    "cafeteria_bar": ("hosteleria", "cafetería o bar de barrio: desayunos, cafés, bocadillos, tapas y bebidas"),
    "restaurante": ("hosteleria", "restaurante de cocina mediterránea con menú del día, carta y vinos"),
    "hotel": ("hosteleria", "hotel urbano de tres o cuatro estrellas: alojamiento, desayunos, salas y extras"),
    "comida_rapida": ("hosteleria", "pizzería, hamburguesería o kebab con comida para llevar y a domicilio"),
    "catering": ("hosteleria", "catering para eventos de empresa, bodas y comuniones"),
    "estacion_servicio": ("gasolinera", "estación de servicio con carburantes, tienda y lavado"),
    "lavado_vehiculos": ("gasolinera", "centro de lavado y cuidado rápido del vehículo junto a una gasolinera"),
    "electricidad": ("suministros", "comercializadora de electricidad: potencia, energía, peajes e impuestos"),
    "agua": ("suministros", "empresa municipal de aguas: abastecimiento, saneamiento, contadores y tasas"),
    "telecomunicaciones": ("suministros", "operador de fibra, móvil y televisión para hogares y pymes"),
    "gas_combustibles": ("suministros", "distribuidora de gas natural, propano y gasóleo de calefacción"),
    "asesoria": ("profesional", "asesoría fiscal, contable y laboral para autónomos y pymes"),
    "abogados": ("profesional", "despacho de abogados: civil, mercantil, laboral y procesal"),
    "arquitectura": (
        "profesional",
        "estudio de arquitectura e ingeniería técnica: proyectos, licencias, certificados",
    ),
    "consultoria_it": ("profesional", "consultor informático autónomo: desarrollo, soporte, auditorías"),
    "diseno_marketing": ("profesional", "estudio de diseño gráfico, web y marketing digital"),
    "traduccion": ("profesional", "traductor e intérprete jurado, revisión y localización"),
    "fotografia": ("profesional", "fotógrafo y videógrafo profesional de eventos, producto y corporativo"),
    "reformas": ("construccion", "empresa de reformas integrales de viviendas y locales"),
    "instalaciones": ("construccion", "instalador de fontanería, electricidad y climatización"),
    "carpinteria": ("construccion", "carpintería de madera y aluminio: puertas, ventanas, armarios"),
    "pintura": ("construccion", "pintura, pladur, impermeabilización y aislamiento"),
    "obra_civil": ("construccion", "movimiento de tierras, excavaciones, hormigonado y urbanización"),
    "ferreteria": ("comercio_minorista", "ferretería y suministro industrial al por menor"),
    "papeleria": ("comercio_minorista", "papelería, material de oficina y consumibles de impresión"),
    "moda": ("comercio_minorista", "tienda de ropa, calzado y complementos"),
    "electronica": ("comercio_minorista", "tienda de informática, electrónica y telefonía"),
    "recambios": ("comercio_minorista", "recambios y accesorios del automóvil"),
    "floristeria": ("comercio_minorista", "floristería y centro de jardinería"),
    "muebles": ("comercio_minorista", "tienda de muebles, colchones y decoración"),
    "software_saas": ("saas_ue", "software en la nube por suscripción para empresas"),
    "hosting": ("saas_ue", "alojamiento web, servidores, dominios y almacenamiento en la nube"),
    "publicidad_online": ("saas_ue", "plataforma de publicidad digital y análisis de campañas"),
    "local_comercial": ("alquiler", "arrendador de un local comercial a pie de calle"),
    "oficina": ("alquiler", "arrendador de oficinas y despachos con servicios"),
    "nave_industrial": ("alquiler", "arrendador de naves industriales y almacenes"),
    "garaje_trastero": ("alquiler", "arrendador de plazas de garaje y trasteros para empresas"),
    "academia_idiomas": ("formacion", "academia de idiomas para niños, adultos y empresas"),
    "autoescuela": ("formacion", "autoescuela: matrícula, clases prácticas, tasas y permisos"),
    "formacion_empresa": ("formacion", "centro de formación profesional para el empleo y cursos a empresas"),
    "academia_refuerzo": ("formacion", "academia de refuerzo escolar, oposiciones y música"),
    "supermercado_barrio": ("supermercado", "supermercado de barrio con alimentación, droguería y frescos"),
    "fruteria_carniceria": ("supermercado", "frutería, carnicería y charcutería de mercado"),
    "panaderia": ("supermercado", "panadería y pastelería con obrador propio"),
    "drogueria_perfumeria": ("supermercado", "droguería y perfumería de barrio"),
}
# Real brands, chains and companies that no catalog entry may name, as the first 12 hex digits of the SHA-256 of
# their casefolded name; ``has_brand`` hashes every run of one to three words of a text and looks it up. The list
# the catalogs were built with is applied privately and not published, so this public copy vetoes nothing.
BRAND_HASHES: frozenset[str] = frozenset()


def brand_hash(name: str) -> str:
    return hashlib.sha256(name.casefold().encode()).hexdigest()[:12]


def has_brand(text: str) -> bool:
    words = re.findall(r"[\w'&-]+", text.casefold())
    runs = (" ".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1))
    return any(brand_hash(run) in BRAND_HASHES for run in runs)


def validate_concept(concept: list, quantity_kinds) -> list:
    """``concept`` as [description, lo, hi, vat, kind, decimals]; raises ValueError on a malformed entry. Prices are
    rounded to their decimals; a missing decimals field reads 2."""
    if not isinstance(concept, list) or len(concept) not in (5, 6):
        raise ValueError(f"concept {concept!r}: expected [description, lo, hi, vat, kind, decimals]")
    description, lo, hi, vat, kind = concept[:5]
    places = concept[5] if len(concept) == 6 else 2
    if not isinstance(description, str) or not 3 <= len(description.strip()) <= 70:
        raise ValueError(f"concept {concept!r}: description must be 3 to 70 characters")
    if has_brand(description):
        raise ValueError(f"concept {description!r} names a real brand")
    if places not in PRICE_DECIMALS:
        raise ValueError(f"concept {description!r}: decimals {places!r} not in {sorted(PRICE_DECIMALS)}")
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (lo, hi)):
        raise ValueError(f"concept {description!r}: prices must be numbers")
    lo, hi = round(float(lo), places), round(float(hi), places)
    if not 0 < lo <= hi <= MAX_PRICE or hi > lo * MAX_PRICE_SPREAD:
        raise ValueError(f"concept {description!r}: price range {lo}..{hi} is not plausible")
    if vat not in VAT_RATES:
        raise ValueError(f"concept {description!r}: VAT {vat!r} not in {sorted(VAT_RATES)}")
    if kind not in quantity_kinds:
        raise ValueError(f"concept {description!r}: quantity kind {kind!r} unknown")
    return [description.strip(), lo, hi, vat, kind, places]


def validate_name(name: str) -> str:
    """A company name stripped of any legal-form suffix; raises ValueError on a malformed or branded one."""
    if not isinstance(name, str):
        raise ValueError(f"name {name!r} is not a string")
    stripped = LEGAL_FORM_SUFFIX.sub("", name.strip()).strip(" ,")
    if not 3 <= len(stripped) <= 48 or re.search(r"[@/\\<>{}|]|https?:|www\.|\.(com|es|net)\b", stripped, re.I):
        raise ValueError(f"name {name!r} is malformed")
    if has_brand(stripped):
        raise ValueError(f"name {name!r} names a real brand")
    return stripped


def validate_text(text: str, max_len: int = 400) -> str:
    """A footer or payment sentence; raises ValueError on a malformed or branded one, or one stating a payment
    period in any form other than "Pago a N días", the only one the layout keeps coherent with the due date."""
    if not isinstance(text, str) or not 15 <= len(text.strip()) <= max_len:
        raise ValueError(f"text {text!r} must be 15 to {max_len} characters")
    if has_brand(text) or re.search(r"https?:|www\.|@", text):
        raise ValueError(f"text {text!r} names a brand, a web address or an e-mail")
    periods = re.findall(r"\d+\s*(?:días|dias|meses|semanas)", text)
    if periods and not all(re.search(rf"Pago a {re.escape(p)}", text) for p in periods):
        raise ValueError(f"text {text!r} states a payment period other than 'Pago a N días'")
    return text.strip()


def deduplicated(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = re.sub(r"\W+", " ", item.casefold()).strip()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


@cache
def load_catalog(name: str) -> dict:
    """The validated catalog ``llm_catalogs/<name>.yaml``, empty until ``catalog_llm`` has built it."""
    path = CATALOG_DIR / f"{name}.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
