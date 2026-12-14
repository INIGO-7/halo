"""Builds the language-model catalogs of ``llm_catalogs/`` once, through an open-weight model whose license lets its
outputs build training data (``llm_api.PROVIDERS``): billable concepts and invented company names per activity,
footer sentences and street names. Every entry passes the rules of ``catalogs`` before it is written; raw answers
are cached so a rerun spends nothing.

    python -m invoice_vlm.gen.catalog_llm --model <id> --env-file ../.env --cache /scratch/catalog_cache
"""

import argparse
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from invoice_vlm.gen.catalogs import (
    ACTIVITIES,
    CATALOG_DIR,
    deduplicated,
    has_brand,
    validate_concept,
    validate_name,
    validate_text,
)
from invoice_vlm.gen.llm_api import ATTEMPTS, PROVIDERS, Provider, Spend, post, read_key
from invoice_vlm.gen.semantic import QUANTITY_KINDS

logger = logging.getLogger(__name__)

MIN_CONCEPTS = 40
MIN_LEGAL_NAMES = 25
MIN_BRANDS = 10
PAYMENT_METHOD_WORDS = re.compile(
    r"transferencia|domicilia|recibo|tarjeta|efectivo|contado|confirming|pagaré|cheque|bizum|paypal", re.I
)
PERIOD_WORDS = re.compile(r"\b(días|dias|meses|mes|semanas)\b", re.I)
SYSTEM = (
    "Eres un experto en facturación de pymes españolas y ayudas a construir un generador de facturas 100 % "
    "sintéticas. Todo lo que escribes es inventado y genérico: nunca nombras marcas, cadenas ni empresas reales. "
    "Respondes solo con un objeto JSON válido, sin texto alrededor ni bloques de código."
)
QUANTITY_HELP = {
    "unit": "unidades sueltas (1 a 6)",
    "units_small": "unidades (1 a 6)",
    "units_mid": "unidades (1 a 24)",
    "units_big": "unidades a granel o cajas (1 a 150)",
    "one": "cantidad 1: cuota, servicio cerrado o partida alzada",
    "hours": "horas de trabajo",
    "days": "días de un mes (28 a 31)",
    "weeks": "semanas (1 a 6)",
    "months": "meses (1 a 12)",
    "nights": "noches (1 a 7)",
    "liters": "litros (5 a 75)",
    "kg": "kilos (0,2 a 25)",
    "m2": "metros cuadrados (3 a 180)",
    "m3": "metros cúbicos (3 a 60)",
    "km": "kilómetros (20 a 900)",
    "kwh": "kWh consumidos (40 a 950)",
    "kw_days": "kW contratados por días (80 a 460)",
}
FOOTER_LISTS = {
    "payment_terms": (
        30,
        "notas breves de pago para el pie de una factura (recordatorios, referencia en el pago, envío de "
        "justificante, recargos por demora). Si una nota fija un plazo, escríbelo exactamente como «Pago a N días "
        "fecha factura.» con cifras; ninguna otra nota menciona días, meses ni semanas. Ninguna nombra la forma de "
        "pago (transferencia, recibo, tarjeta, efectivo, confirming, pagaré…).",
    ),
    "privacy": (30, "cláusulas de protección de datos (RGPD y LOPDGDD) de una o dos frases"),
    "conditions": (25, "condiciones generales de venta o servicio de dos a cuatro frases"),
    "fine_claims": (20, "frases sobre reclamaciones por defectos, faltas o incidencias del servicio"),
    "fine_late_payment": (20, "frases sobre intereses de demora, impagos y gastos de devolución"),
    "fine_data": (20, "frases breves sobre el tratamiento de datos personales"),
    "fine_jurisdiction": (20, "frases sobre jurisdicción competente y devoluciones"),
}


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("answer holds no JSON object")
    return json.loads(text[start : end + 1])


def ask(provider: Provider, model: str, key: str, spend: Spend, prompt: str, cache_path: Path) -> dict:
    """The JSON object the model answers to ``prompt``, from ``cache_path`` when a previous run saved it."""
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    body = {
        "model": model,
        "temperature": 0.8,
        "max_tokens": 16000,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
    }
    for attempt in range(ATTEMPTS):
        spend.require_budget()
        answer = post(provider, key, "/chat/completions", body)
        spend.add_tokens(answer.get("usage", {}))
        try:
            result = _json_object(answer["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError) as exc:
            logger.warning("%s: attempt %d gave no JSON object: %s", cache_path.stem, attempt + 1, type(exc).__name__)
            continue
        cache_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return result
    raise RuntimeError(f"{cache_path.stem}: no JSON answer in {ATTEMPTS} attempts")


def _activity_prompt(description: str) -> str:
    kinds = "; ".join(f"{k} = {v}" for k, v in QUANTITY_HELP.items())
    return (
        f"Actividad del emisor: {description}.\n"
        "Devuelve un objeto JSON con tres claves:\n"
        '- "concepts": 60 conceptos facturables distintos y habituales de esta actividad, cada uno como '
        "[descripción, precio_min, precio_max, tipo_iva, tipo_cantidad, decimales]. La descripción es la línea tal "
        "como se imprime en una factura o ticket español (mezcla estilos: cortas, con medidas o formato, con "
        "referencia de artículo inventada, abreviadas), de 3 a 70 caracteres. Los precios son el precio unitario "
        "habitual en euros en España: IVA incluido si se vende al público en mostrador, sin IVA si se factura a "
        "empresas; precio_max como mucho 20 veces precio_min. tipo_iva es el tipo español que corresponde (21, 10, "
        "4 o 0). tipo_cantidad es uno de: "
        f"{kinds}. decimales es 2, salvo carburantes (3) o energía por kWh o kW·día (4).\n"
        '- "legal_names": 40 razones sociales inventadas y verosímiles para empresas españolas de esta actividad, '
        "SIN la forma jurídica (sin S.L., S.A., etc.). Varía el estilo: apellidos, topónimos genéricos, siglas, "
        "palabras del oficio, nombres inventados.\n"
        '- "brands": 20 nombres comerciales inventados (rótulo del negocio), distintos de las razones sociales.\n'
        "Nada de marcas, cadenas, franquicias ni empresas reales."
    )


def _footer_prompt() -> str:
    lists = "\n".join(f'- "{name}": {n} {what}.' for name, (n, what) in FOOTER_LISTS.items())
    return (
        "Escribe textos para el pie de facturas españolas de pymes, en español correcto y formal, variados en "
        "longitud y tono, sin nombres de empresas, direcciones web, correos ni marcas. Devuelve un objeto JSON con "
        f"estas claves, cada una una lista de cadenas:\n{lists}"
    )


def _streets_prompt() -> str:
    return (
        "Devuelve un objeto JSON con dos listas de nombres genéricos de vías españolas, sin el tipo de vía:\n"
        '- "street_names": 200 nombres frecuentes en callejeros españoles (santos, oficios, árboles, ríos, '
        "fechas escritas con letras, personajes históricos, accidentes geográficos), como «de los Almendros» o "
        "«Virgen del Rosario». Sin cifras.\n"
        '- "industrial_estates": 60 nombres de polígonos industriales genéricos, sin la palabra «Polígono», como '
        "«Los Llanos» o «Camino de la Vega». Sin cifras."
    )


def _kept(items, validate) -> tuple[list, int]:
    kept, dropped = [], 0
    for item in items or ():
        try:
            kept.append(validate(item))
        except ValueError as exc:
            dropped += 1
            logger.debug("dropped: %s", exc)
    return kept, dropped


def build_activity(raw: dict) -> tuple[dict, int]:
    """The validated activity entry from a raw answer, and how many items were dropped."""
    concepts, bad_concepts = _kept(raw.get("concepts"), lambda c: validate_concept(c, QUANTITY_KINDS))
    seen: set[str] = set()
    unique = []
    for concept in concepts:
        if concept[0].casefold() not in seen:
            seen.add(concept[0].casefold())
            unique.append(concept)
    legal, bad_legal = _kept(raw.get("legal_names"), validate_name)
    brands, bad_brands = _kept(raw.get("brands"), validate_name)
    entry = {"concepts": unique, "legal_names": deduplicated(legal), "brands": deduplicated(brands)}
    return entry, bad_concepts + bad_legal + bad_brands


def _payment_term(text: str) -> str:
    text = validate_text(text)
    if PAYMENT_METHOD_WORDS.search(text):
        raise ValueError(f"payment note {text!r} names a payment method")
    if PERIOD_WORDS.search(text) and not re.fullmatch(r".*Pago a \d+ días fecha factura\..*", text):
        raise ValueError(f"payment note {text!r} states a period other than 'Pago a N días fecha factura.'")
    return text


def _street_name(text: str) -> str:
    if not isinstance(text, str) or not 3 <= len(text.strip()) <= 40 or re.search(r"\d", text) or has_brand(text):
        raise ValueError(f"street name {text!r} is malformed")
    return text.strip()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="nebius")
    parser.add_argument("--model", required=True, help="the provider's model id, e.g. an open Gemma or Qwen")
    parser.add_argument("--env-file", type=Path, default=None, help="file holding the provider's key")
    parser.add_argument("--cache", type=Path, required=True, help="directory of raw answers (outside the repo)")
    parser.add_argument("--out", type=Path, default=CATALOG_DIR)
    parser.add_argument("--budget", type=float, default=5.0, help="stop spending past this many USD")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    provider = PROVIDERS[args.provider]
    key = read_key(provider, args.env_file)
    spend = Spend(provider, args.budget)
    args.cache.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)

    jobs = {f"activity_{name}": _activity_prompt(description) for name, (_, description) in ACTIVITIES.items()}
    jobs["footers"] = _footer_prompt()
    jobs["streets"] = _streets_prompt()
    with ThreadPoolExecutor(args.workers) as pool:
        answers = dict(
            zip(
                jobs,
                pool.map(
                    lambda job: ask(provider, args.model, key, spend, jobs[job], args.cache / f"{job}.json"), jobs
                ),
                strict=True,
            )
        )
    logger.info("spent %.2f USD (%d input, %d output tokens)", spend.usd, spend.input_tokens, spend.output_tokens)

    activities, legal_seen = {}, set()
    for name, (sector, _) in ACTIVITIES.items():
        entry, dropped = build_activity(answers[f"activity_{name}"])
        entry["legal_names"] = [n for n in entry["legal_names"] if n.casefold() not in legal_seen]
        legal_seen.update(n.casefold() for n in entry["legal_names"])
        counts = (len(entry["concepts"]), len(entry["legal_names"]), len(entry["brands"]))
        logger.info("%-22s %3d concepts %3d names %3d brands (%d dropped)", name, *counts, dropped)
        if any(c < m for c, m in zip(counts, (MIN_CONCEPTS, MIN_LEGAL_NAMES, MIN_BRANDS), strict=True)):
            raise RuntimeError(f"activity {name} kept too few entries {counts}; delete its cache file and rerun")
        activities[name] = {"sector": sector, **entry}

    footers = {}
    for name in FOOTER_LISTS:
        validate = _payment_term if name == "payment_terms" else validate_text
        kept, dropped = _kept(answers["footers"].get(name), validate)
        footers[name] = deduplicated(kept)
        logger.info("footer %-18s %3d kept (%d dropped)", name, len(footers[name]), dropped)
    streets = {}
    for name in ("street_names", "industrial_estates"):
        kept, dropped = _kept(answers["streets"].get(name), _street_name)
        streets[name] = deduplicated(kept)
        logger.info("streets %-18s %3d kept (%d dropped)", name, len(streets[name]), dropped)

    header = (
        f"# Generated once by invoice_vlm.gen.catalog_llm ({args.provider}, {args.model}) and validated by "
        "invoice_vlm.gen.catalogs.\n"
    )
    for name, data in (("activities", activities), ("footers", footers), ("streets", streets)):
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120, default_flow_style=None)
        (args.out / f"{name}.yaml").write_text(header + text, encoding="utf-8")
    logger.info("wrote %s", args.out)


if __name__ == "__main__":
    main()
