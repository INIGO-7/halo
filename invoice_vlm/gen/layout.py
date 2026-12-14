"""Layout layer: how a document looks. Template families are discovered from ``templates/<family>/`` (a
``family.yaml`` and a ``template.html.j2``), so adding one touches no code; each sample draws its family's
parameters from the layout seed and the layout decides the printed text the label must match."""

import random
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from invoice_vlm.gen.arithmetic import round_cents
from invoice_vlm.gen.catalogs import load_catalog
from invoice_vlm.gen.distributions import KINDS, choose_param
from invoice_vlm.gen.formats import (
    ALT_DATE_FORMATS,
    ALT_TAX_ID_STYLES,
    format_date,
    issuer_tax_id_style,
    number_style,
    printed_tax_id,
)
from invoice_vlm.gen.logos import build_logo
from invoice_vlm.gen.semantic import Document

TEMPLATES_DIR = Path(__file__).with_name("templates")
CURRENCY_SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF"}
SPLITS = ("train", "heldout")
DENSITIES = ("normal", "compact", "tight")
DOCUMENT_TITLES = {
    "factura": ("FACTURA", "Factura"),
    "rectificativa": ("FACTURA RECTIFICATIVA", "Factura rectificativa"),
    "factura_simplificada": ("FACTURA SIMPLIFICADA", "Factura simplificada"),
    "no_factura": ("DOCUMENTO", "Documento"),  # its families print their own titles
}
ABONO_TITLES = ("ABONO", "Abono")
VAT_CODES = "ABCDE"
PADDED_VAT_RATES = (Decimal(21), Decimal(10), Decimal(4))
MULTIPAGE_BREAK_LINE = 30


@dataclass(frozen=True)
class Family:
    name: str
    kind: str
    split: str
    params: dict[str, list]
    words: dict[str, list[str]]
    desc_max_chars_by_width: dict[int, int]
    sectors: tuple[str, ...] = ()  # when set, the family prints only documents of these sectors
    nonfiscal_types: tuple[str, ...] = ()  # the no_factura subtypes the family prints
    amount_only_lines: bool = False  # the family can print lines without quantity and unit price columns
    sector_exclusive: bool = True  # its sectors print only through dedicated families; else it joins their pool
    weight: float = 1.0  # relative chance among the eligible families, unless the profile weights it


@cache
def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATES_DIR), undefined=StrictUndefined, autoescape=True, trim_blocks=True
    )


@cache
def discover_families() -> tuple[Family, ...]:
    """Every family under ``templates/``, its parameter space merged over the kind's defaults."""
    defaults = yaml.safe_load((TEMPLATES_DIR / "defaults.yaml").read_text(encoding="utf-8"))
    for key, sentences in load_catalog("footers").items():  # the catalog's footer sentences join the invoice kind's
        defaults["invoice"]["words"][key] = defaults["invoice"]["words"][key] + sentences
    families = []
    for spec_path in sorted(TEMPLATES_DIR.glob("*/family.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        kind, split = spec["kind"], spec["split"]
        if kind not in KINDS or split not in SPLITS:
            raise ValueError(f"{spec_path}: kind must be one of {KINDS} and split one of {SPLITS}")
        if not (spec_path.parent / "template.html.j2").is_file():
            raise FileNotFoundError(f"Family {spec_path.parent.name} has no template.html.j2")
        base = defaults[kind]
        families.append(
            Family(
                name=spec_path.parent.name,
                kind=kind,
                split=split,
                params={**base["params"], **spec.get("params", {})},
                words={**base["words"], **spec.get("words", {})},
                desc_max_chars_by_width={int(k): v for k, v in spec.get("desc_max_chars_by_width", {}).items()},
                sectors=tuple(spec.get("sectors", ())),
                nonfiscal_types=tuple(spec.get("nonfiscal_types", ())),
                amount_only_lines=spec.get("amount_only_lines", False),
                sector_exclusive=spec.get("sector_exclusive", True),
                weight=float(spec.get("weight", 1.0)),
            )
        )
    return tuple(families)


def eligible_families(doc: Document, families: tuple[Family, ...]) -> list[Family]:
    """The families of ``doc``'s kind that can print it: those dedicated to its sector when any exists, else the
    general ones; a no_factura document goes to the families of its subtype."""
    same_kind = [f for f in families if f.kind == doc.kind]
    if "lines.quantity" in doc.unprinted:
        same_kind = [f for f in same_kind if f.amount_only_lines]
    if doc.kind == "no_factura":
        return [f for f in same_kind if doc.extra["nonfiscal"]["type"] in f.nonfiscal_types]
    dedicated = [f for f in same_kind if doc.sector in f.sectors and f.sector_exclusive]
    joining = [f for f in same_kind if doc.sector in f.sectors and not f.sector_exclusive]
    return (dedicated or [f for f in same_kind if not f.sectors]) + joining


def select_families(selection: str, names: tuple[str, ...] = ()) -> tuple[Family, ...]:
    """Families of a split (``train``, ``heldout`` or ``all``), optionally narrowed to ``names``."""
    families = [f for f in discover_families() if selection == "all" or f.split == selection]
    if names:
        families = [f for f in families if f.name in names]
    return tuple(families)


def sample_layout(family: Family, rng: random.Random) -> dict:
    params = {key: choose_param(rng, family.kind, key, choices) for key, choices in sorted(family.params.items())}
    params["words"] = {key: rng.choice(choices) for key, choices in sorted(family.words.items())}
    params["logo_seed"] = rng.randrange(2**31)
    return params


def printed_document(doc: Document, family: Family, params: dict) -> Document:
    """The document with the text transforms the family prints (upper case, truncation on narrow tickets)."""
    descriptions = [ln.description for ln in doc.lines]
    if params.get("desc_upper"):
        descriptions = [d.upper() for d in descriptions]
    max_chars = family.desc_max_chars_by_width.get(params.get("width_mm"))
    if max_chars:
        descriptions = [d[:max_chars].rstrip() for d in descriptions]
    return doc.with_descriptions(descriptions)


def initial_density(n_lines: int) -> str:
    """The density a document starts at; the build steps to the next one while the page overflows."""
    if n_lines <= 14:
        return "normal"
    if n_lines <= 26:
        return "compact"
    return "tight"


def _coherent_terms(terms: str, due_days: int | None) -> str:
    """``terms`` unless it names a payment period other than ``due_days``; then the period the due date implies."""
    if due_days is None:
        return terms
    if terms == "Due on receipt":
        return terms if due_days == 0 else f"Net {due_days}"
    stated = re.search(r"Pago a (\d+) días|(\d+) days|Net (\d+)", terms)
    if stated is None or int(next(g for g in stated.groups() if g)) == due_days:
        return terms
    if stated.group(1) is not None:
        return f"Pago a {due_days} días fecha factura." if due_days else "Pago al contado."
    return f"Net {due_days}" if due_days else "Due on receipt"


def build_context(doc: Document, params: dict, density: str) -> dict:
    """Everything a template prints, already formatted; the template only arranges it."""
    style = number_style(params, doc.document_type)
    spaced = params["percent_spaced"]
    money, num = style.money, style.number

    def pct(value: Decimal) -> str:
        return style.percent(value, spaced)

    def date(value):
        return format_date(value, params["date_format"]) if value is not None else None

    def party(p, issuer=False):
        if p is None:
            return None
        spanish = p.tax_id_printed is None and len(p.tax_id) == 9
        unprinted = issuer and "supplier.tax_id" in doc.unprinted
        logo = None
        if issuer and p.is_company and params["show_logo"]:
            logo = build_logo(random.Random(params["logo_seed"]), p.brand or p.name, params["accent"])
        place = params.get("issuer_tax_id_place") if issuer else None
        logo_only = logo is not None and not unprinted and params.get("issuer_logo_only")
        return {
            "brand": p.brand if issuer and not logo_only else None,
            "logo": logo,
            "name": p.name,
            "tax_id": None
            if unprinted
            else printed_tax_id(p, issuer_tax_id_style(params) if issuer else params["tax_id_style"]),
            "tax_id_alt": None if unprinted else printed_tax_id(p, ALT_TAX_ID_STYLES[params["tax_id_style"]]),
            "vat_number": None if unprinted else (f"ES{p.tax_id}" if spanish else printed_tax_id(p, "plain")),
            "address_lines": list(p.address_lines),
            "phone": p.phone,
            "email": p.email,
            "is_company": p.is_company,
            "tax_id_in_footer": issuer and not unprinted and (logo_only or place in ("footer", "registry")),
            "tax_id_in_registry": issuer and not unprinted and place == "registry" and p.is_company,
            "tax_id_bare": issuer and place == "bare",  # under the letterhead with no NIF caption
            "name_in_footer": bool(logo_only),  # the letterhead is the logo alone; name and NIF sit in the footer
            "tax_id_in_grid": False,  # a template that prints the NIF in its header grid sets it
        }

    t = doc.totals
    rates = [r.vat_rate for r in t.tax_rows]
    codes = {rate: VAT_CODES[i] for i, rate in enumerate(rates)}
    lines = [
        {
            "description": ln.description,
            "qty": num(ln.quantity),
            "unit_price": num(ln.unit_price),
            "unit_price_money": money(ln.unit_price),
            "discount": pct(ln.discount_pct) if ln.discount_pct is not None else "",
            "vat": pct(ln.vat_rate),
            "vat_code": codes[ln.vat_rate],
            "amount": money(ln.amount),
            "amount_num": num(ln.amount),
        }
        for ln in doc.lines
    ]
    tax_rows = [
        {
            "rate": pct(r.vat_rate),
            "code": codes[r.vat_rate],
            "base": money(r.base),
            "vat": money(r.vat_amount),
            "s_rate": pct(r.surcharge_rate) if r.surcharge_rate is not None else None,
            "s_amount": money(r.surcharge_amount) if r.surcharge_amount is not None else None,
            "gross": money(r.gross),
        }
        for r in t.tax_rows
    ]
    zero = Decimal(0)
    if params.get("tax_table_padded") and doc.regime in ("general", "irpf") and doc.currency == "EUR":
        # an ERP prints every rate it knows; the label lists only rates with a base
        printed_rates = sorted({*rates, *PADDED_VAT_RATES}, reverse=True)
        by_rate = dict(zip(rates, tax_rows, strict=True))
        nil = money(Decimal("0.00"))
        empty = {"base": nil, "vat": nil, "s_rate": None, "s_amount": None, "gross": nil}
        tax_rows = [by_rate.get(rate) or {"rate": pct(rate), "code": "", **empty} for rate in printed_rates]
    vat_total = sum((r.vat_amount for r in t.tax_rows), zero)
    surcharge_total = sum((r.surcharge_amount or zero for r in t.tax_rows), zero)
    upper_title, title = DOCUMENT_TITLES[doc.document_type]
    if doc.document_type == "rectificativa" and params.get("abono_title"):
        upper_title, title = ABONO_TITLES
    due_days = (doc.due_date - doc.issue_date).days if doc.due_date is not None else None
    break_after = min(MULTIPAGE_BREAK_LINE, len(lines) // 2) - 1 if doc.multipage else None
    for i, line in enumerate(lines):
        line["break_after"] = i == break_after
    carry = money(sum(t.line_amounts[: break_after + 1], zero)) if break_after is not None else None
    refs = doc.extra
    rectifies = None
    extras_rng = random.Random(params["logo_seed"] + 1)  # amounts of rows printed beside the label's figures
    after_total = None
    if t.total > 0 and params.get("after_total", "none") != "none":
        w = params["words"]
        if params["after_total"] == "on_account":
            paid = round_cents(t.total * Decimal(extras_rng.randint(15, 70)) / 100)
            after_total = [(w["on_account"], money(paid)), (w["pending"], money(t.total - paid))]
        else:
            after_total = [(w["paid"], money(Decimal("0.00"))), (w["pending"], money(t.total))]
    loyalty = None
    if params.get("loyalty", "none") != "none":
        loyalty = {
            "kind": params["loyalty"],
            "points": extras_rng.randint(1, 60),
            "balance": extras_rng.randint(80, 4200),
            "wallet": money(Decimal(extras_rng.randint(50, 4000)) / 100),
            "top_up": money(Decimal(extras_rng.choice((5, 10, 20, 25, 50)))),
        }
    if doc.rectifies is not None:
        rectifies = f"Rectifica la factura nº {doc.rectifies[0]} de fecha {date(doc.rectifies[1])}"
    return {
        "p": params,
        "w": {
            **params["words"],
            **(
                {"payment_terms": _coherent_terms(params["words"]["payment_terms"], due_days)}
                if "payment_terms" in params["words"]
                else {}
            ),
        },
        "title": title,
        "title_upper": upper_title,
        "document_type": doc.document_type,
        "number": None if "invoice_number" in doc.unprinted else doc.invoice_number,
        "date": date(doc.issue_date),
        "date_alt": format_date(doc.issue_date, ALT_DATE_FORMATS[params["date_format"]]),
        "due_date": date(doc.due_date),
        "payment": doc.payment_method,
        "supplier": party(doc.supplier, issuer=True),
        "customer": party(doc.customer),
        "lines": lines,
        "n_lines": len(lines),
        "density": density,
        "show_qty": "lines.quantity" not in doc.unprinted,
        "show_line_vat": "lines.vat_rate" not in doc.unprinted,
        "show_vat": "tax_breakdown" not in doc.unprinted,
        "has_discounts": any(ln.discount_pct is not None for ln in doc.lines),
        "tax_rows": tax_rows,
        "has_surcharge": any(r.surcharge_rate is not None for r in t.tax_rows),
        "subtotal": money(t.subtotal),
        "global_discount": (
            {"pct": pct(doc.global_discount_pct), "amount": money(-t.global_discount_amount)}
            if doc.global_discount_pct is not None
            else None
        ),
        "taxable_base": money(t.withholding_base),
        "vat_total": money(vat_total),
        "surcharge_total": money(surcharge_total),
        "withholding": (
            {"rate": pct(doc.withholding_rate), "amount": money(-abs(t.withholding_amount))}
            if doc.withholding_rate is not None
            else None
        ),
        "supplied": [{"description": d, "amount": money(a)} for d, a in doc.supplied],
        "supplied_total": money(t.supplied_total) if t.supplied_total is not None else None,
        "other_charges": [{"description": d, "amount": money(a)} for d, a in doc.other_charges],
        "total": money(t.total),
        "after_total": after_total,
        "loyalty": loyalty,
        "currency": doc.currency,
        "currency_symbol": CURRENCY_SYMBOLS[doc.currency],
        "fmt": {"date": date, "money": money, "num": num, "pct": pct},
        "nonfiscal": doc.extra.get("nonfiscal"),
        "gross_total": money(sum((r.gross for r in t.tax_rows), zero)),
        "has_payable_split": doc.withholding_rate is not None or bool(doc.supplied) or bool(doc.other_charges),
        "refs": {
            "order": refs["order"],
            "delivery_note": refs["delivery_note"],
            "customer_code": refs["customer_code"],
            "iban": refs["iban"],
            "delivery_date": date(refs["delivery_date"]),
            "print_date": date(refs["print_date"]),
            "print_time": refs["print_time"],
            "payment_date": date(refs["payment_date"]),
            "order_date": date(refs["order_date"]),
            "codes": refs["codes"],
            "period": " - ".join(date(day) for day in refs["period"]),
        },
        "multipage": doc.multipage,
        "page_css": None if doc.multipage else "A4",
        "carry_forward": carry,
        "rectification_mode": doc.rectification_mode,
        "legends": list(doc.legends),
        "rectifies": rectifies,
        "register": doc.extra["register"],
        "prices_include_vat": doc.prices_include_vat,
        "currency_in_numbers": style.currency != "{n}",
    }


def render_html(family: Family, context: dict) -> str:
    return _environment().get_template(f"{family.name}/template.html.j2").render(d=context, **context)
