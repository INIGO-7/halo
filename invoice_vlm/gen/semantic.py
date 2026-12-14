"""Semantic layer: what a document says. Sector, supplier, customer, regime, lines and totals, sampled in that order
from one seed; ``Document.label`` gives the schema-v2 target once the layout has fixed the printed text."""

import dataclasses
import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml
from faker import Faker

from invoice_vlm.gen.arithmetic import LineInput, Totals, compute_totals, decimal_text, round_cents
from invoice_vlm.gen.catalogs import load_catalog
from invoice_vlm.gen.distributions import merge_sectors, probability
from invoice_vlm.gen.geography import build_address, build_email, build_locality, build_phone
from invoice_vlm.gen.nonfiscal import NONFISCAL_WEIGHTS, build_nonfiscal
from invoice_vlm.gen.tax_ids import (
    EU_VAT_COUNTRIES,
    build_cif,
    build_dni,
    build_eu_vat,
    build_foreign_tax_id,
    build_nie,
)
from invoice_vlm.gen.trade_names import build_trade_name, with_legal_form

SECTORS_PATH = Path(__file__).with_name("sectors.yaml")
MAX_LINES = 40
TICKET_MAX_KG = 2.5
MAX_MULTIPAGE_LINES = 70
# Lines of a full invoice, from the real-document survey (aggregates: 45 % of documents hold one line, 16 % two)
# with one-line invoices raised so the whole mix, tickets and multi-line utility bills included, lands near it; 0 is
# the long tail, 9 to MAX_LINES.
REAL_LINE_COUNTS = {1: 56, 2: 14, 3: 6, 4: 5, 5: 4, 6: 3, 7: 3, 8: 3, 0: 10}
QR_CELLS = 15 * 15
RECTIFICATIVA_MODES = {"full": 0.35, "partial": 0.4, "rebate": 0.25}
REBATE_REASONS = (
    "Abono por devolución de mercancía",
    "Abono por rappel anual",
    "Bonificación comercial",
    "Abono por error en precio",
    "Abono por servicio no prestado",
)
DESCRIPTION_QUALIFIERS = (
    " según presupuesto nº {n} aceptado",
    " correspondiente al pedido {ref}",
    " incluye material, transporte y desplazamiento",
    " (período {month} {year})",
    " conforme a las condiciones particulares del contrato",
    " - entrega parcial, resto pendiente de servir",
)
DATE_RANGE = (dt.date(2024, 1, 1), dt.date(2026, 12, 31))
REGIME_NOTES = {
    "exento": "exento",
    "no_sujeto": "no_sujeto",
    "isp": "inversion_sujeto_pasivo",
    "intracom": "intracomunitaria",
    "reverse_charge": "inversion_sujeto_pasivo",
    "foreign_zero": "no_sujeto",  # a supplier outside the Spanish VAT area that charges no VAT
    "export": "exento",  # a Spanish supplier selling to a customer outside the EU
}
HIDDEN_VAT_REGIMES = frozenset(("reverse_charge", "foreign_zero", "export"))
ZERO_VAT_REGIMES = frozenset(REGIME_NOTES)
REGIME_LEGENDS = {
    "no_sujeto": (
        "Operación no sujeta a IVA en virtud del artículo 7 de la Ley 37/1992.",
        "Operación no sujeta al IVA (art. 7.1º LIVA): transmisión de la totalidad del patrimonio empresarial.",
        "Servicio no sujeto a IVA por reglas de localización (art. 69 Ley 37/1992).",
        "No sujeto a IVA. Art. 7 de la Ley del IVA.",
    ),
    "reverse_charge": (
        "Reverse charge: VAT to be accounted for by the recipient (Art. 196, Council Directive 2006/112/EC).",
        "Reverse charge applies. The customer is liable to account for VAT.",
        "VAT reverse charge - Article 196 Directive 2006/112/EC.",
    ),
    "foreign_zero": (
        "VAT not applicable.",
        "Outside the scope of EU VAT: services supplied by a non-EU business.",
        "No VAT charged. Supply outside the scope of VAT.",
        "Tax not applicable - export of services.",
        "VAT: not applicable (non-EU supplier).",
        "IVA no aplicable / VAT not applicable.",
    ),
    "exento": (
        "Operación exenta de IVA en virtud del artículo 20.Uno.9º de la Ley 37/1992.",
        "Exento de IVA según el art. 20 de la Ley 37/1992 del Impuesto sobre el Valor Añadido.",
    ),
    "export": (
        "Exportación exenta de IVA (art. 21 de la Ley 37/1992).",
        "Operación exenta de IVA por exportación, artículo 21.1º Ley 37/1992.",
        "Exento de IVA - entrega de bienes con destino fuera de la UE (art. 21 LIVA).",
        "Export sale, VAT exempt (art. 21 Spanish VAT Act). Exenta de IVA.",
    ),
    "isp": (
        "Inversión del sujeto pasivo conforme al art. 84.Uno.2º f) de la Ley 37/1992 del IVA.",
        "Operación con inversión del sujeto pasivo (art. 84.Uno.2º f LIVA). El IVA lo declara el destinatario.",
    ),
    "intracom": (
        "Operación intracomunitaria no sujeta a IVA en España (arts. 69 y 84 Ley 37/1992). Inversión del sujeto pasivo.",
        "Prestación de servicios intracomunitaria. Reverse charge, art. 196 Directiva 2006/112/CE.",
    ),
}
FOREIGN_CURRENCIES = {"USD": 0.5, "GBP": 0.3, "CHF": 0.2}
FOREIGN_ISSUERS = {  # currency -> (tax ID scheme, Faker locale, country, e-mail TLD) choices, by weight
    "USD": ((("ein", "en_US", "United States", "com"), 0.65), (("ie", "en_IE", "Ireland", "ie"), 0.35)),
    "GBP": ((("gb", "en_GB", "United Kingdom", "co.uk"), 1.0),),
    "CHF": ((("che", "de_CH", "Switzerland", "ch"), 1.0),),
}
FOREIGN_MAILBOXES = ("billing", "accounts", "invoices", "finance", "ar", "hello")
SINGLE_TRIP_SECTORS = frozenset(("peaje", "transporte"))  # one toll, parking stay or journey per ticket
FOREIGN_CONCEPTS = (  # (description, price lo, price hi, VAT %, quantity kind)
    ("Software licence - annual subscription", 300, 9000, 0, "units_small"),
    ("Cloud hosting - monthly plan", 40, 2400, 0, "units_small"),
    ("Consulting services (hours)", 90, 260, 0, "hours"),
    ("Professional services - project milestone", 1200, 18000, 0, "units_small"),
    ("Online advertising campaign", 250, 12000, 0, "units_small"),
    ("API usage overage", 15, 900, 0, "units_small"),
    ("Technical support plan", 150, 3000, 0, "units_small"),
    ("Translation services (per 100 words)", 6, 14, 0, "units_big"),
    ("Market research report", 400, 6000, 0, "units_small"),
    ("Conference registration fee", 250, 1900, 0, "units_small"),
    ("Data storage add-on (TB)", 20, 120, 0, "units_small"),
    ("Training workshop - on-site", 800, 7500, 0, "units_small"),
    ("Design services (hours)", 60, 180, 0, "hours"),
    ("Spare parts shipment", 30, 1500, 0, "units_small"),
    ("Freight and handling", 80, 1200, 0, "units_small"),
)
OTHER_CHARGES = (  # (description, amount lo, amount hi): charges outside the VAT base that are not supplied expenses
    ("Tasa de gestión de residuos", 0.5, 18),
    ("Depósito de envases retornables", 1.2, 45),
    ("Tasa turística", 1.0, 22),
    ("Propina", 1.0, 25),
    ("Ecotasa neumáticos", 1.3, 12),
    ("Tasa municipal de ocupación", 3, 60),
    ("Fianza de palés", 6, 90),
)
TICKET_UNPRINTED = ({"invoice_number", "supplier.tax_id"}, {"supplier.tax_id"}, {"invoice_number"})
EU_LOCALES = {"DE": "de_DE", "FR": "fr_FR", "IT": "it_IT", "PT": "pt_PT"}
EU_COUNTRY_NAMES = {"DE": "Alemania", "FR": "Francia", "IT": "Italia", "PT": "Portugal"}
DISCOUNT_CHOICES = ("5", "10", "15", "20", "25", "12.5", "3", "8")
GLOBAL_DISCOUNT_CHOICES = ("2", "3", "5", "10", "7.5")
PAYMENT_METHODS = ("Transferencia bancaria", "Domiciliación bancaria", "Tarjeta", "Contado", "Confirming 60 días")
DUE_DAYS = {"Confirming 60 días": (60,), "Tarjeta": (0,), "Contado": (0,)}  # the rest: DEFAULT_DUE_DAYS
DEFAULT_DUE_DAYS = (0, 15, 30, 30, 45, 60)
TICKET_PAYMENTS = ("Tarjeta", "Efectivo", "Tarjeta contactless")
MONTH_NAMES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
               "noviembre", "diciembre")  # fmt: skip
ACTIVITY_BRAND_PROB = 0.45  # share of catalog-activity companies printing a commercial name
COMPANY_FORM_LETTERS = (("S.A.", "A"), ("Coop", "F"), ("S.C.P", "J"), ("S.Com", "D"), ("S.C.", "J"), ("C.B.", "E"))


def _units(lo: int, hi: int):
    return lambda rng: Decimal(rng.randint(lo, hi))


def _scaled(lo: float, hi: float, places: int):
    def draw(rng: random.Random) -> Decimal:
        return Decimal(f"{rng.uniform(lo, hi):.{places}f}")

    return draw


def _hours(rng: random.Random) -> Decimal:
    value = Decimal(rng.randint(2, 80)) / 2
    return value.quantize(Decimal(1)) if value == value.to_integral_value() else value


QUANTITY_KINDS = {
    "unit": lambda rng: Decimal(rng.choices((1, 2, 3, 4, 5, 6), weights=(10, 6, 3, 2, 1, 1))[0]),
    "nights": _units(1, 7),
    "liters": _scaled(5, 75, 2),
    "kw_days": _scaled(80, 460, 2),
    "kwh": _units(40, 950),
    "days": _units(28, 31),
    "one": lambda rng: Decimal(1),
    "m3": _units(3, 60),
    "hours": _hours,
    "months": lambda rng: Decimal(rng.choice((1, 1, 1, 2, 3, 12))),
    "units_small": _units(1, 6),
    "units_mid": _units(1, 24),
    "units_big": _units(1, 150),
    "m2": _scaled(3, 180, 2),
    "kg": _scaled(0.2, 25, 3),
    "km": _units(20, 900),
    "weeks": _units(1, 6),
}


def _no_factura_label() -> dict:
    """The schema-v2 target of a document that is neither an invoice nor a receipt: every field null or empty."""
    return {
        "schema_version": "2",
        "document_type": "no_factura",
        "invoice_number": None,
        "issue_date": None,
        "supplier": {"name": None, "tax_id": None},
        "customer": {"name": None, "tax_id": None},
        "currency": None,
        "lines": [],
        "tax_breakdown": [],
        "withholding": {"rate": None, "amount": None},
        "supplied_expenses": None,
        "other_charges": None,
        "total": None,
        "regime_notes": None,
    }


@dataclass(frozen=True)
class Party:
    name: str
    tax_id: str
    is_company: bool
    address_lines: tuple[str, ...]
    phone: str | None = None
    email: str | None = None
    brand: str | None = None  # commercial name printed beside the legal one; never a label field
    tax_id_printed: str | None = None  # how a foreign identifier is printed, when it differs from ``tax_id``


@dataclass(frozen=True)
class Line:
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal | None
    vat_rate: Decimal
    amount: Decimal


@dataclass(frozen=True)
class Document:
    sector: str
    regime: str
    document_type: str
    invoice_number: str
    issue_date: dt.date
    due_date: dt.date | None
    supplier: Party
    customer: Party | None
    lines: tuple[Line, ...]
    totals: Totals
    prices_include_vat: bool
    vat_rounding: str
    global_discount_pct: Decimal | None
    withholding_rate: Decimal | None
    supplied: tuple[tuple[str, Decimal], ...]
    payment_method: str
    legends: tuple[str, ...]
    rectifies: tuple[str, dt.date] | None
    rectification_mode: str | None = None
    multipage: bool = False
    currency: str = "EUR"
    other_charges: tuple[tuple[str, Decimal], ...] = ()
    activity: str | None = None  # the catalog activity (llm_catalogs/activities.yaml) whose concepts it bills
    unprinted: frozenset[str] = frozenset()  # label fields the document omits ("invoice_number", "supplier.tax_id")
    extra: dict = field(default_factory=dict)

    @property
    def is_ticket(self) -> bool:
        return self.document_type == "factura_simplificada"

    @property
    def kind(self) -> str:
        """The family kind that prints this document."""
        if self.document_type == "no_factura":
            return "no_factura"
        if self.currency != "EUR":
            return "invoice_en"
        return "ticket" if self.is_ticket else "invoice"

    def label(self) -> dict:
        """The schema-v2 target: exactly the figures and text the document prints."""
        if self.document_type == "no_factura":
            return _no_factura_label()
        t = self.totals
        return {
            "schema_version": "2",
            "document_type": self.document_type,
            "invoice_number": None if "invoice_number" in self.unprinted else self.invoice_number,
            "issue_date": self.issue_date.isoformat(),
            "supplier": {
                "name": self.supplier.name,
                "tax_id": None if "supplier.tax_id" in self.unprinted else self.supplier.tax_id,
            },
            "customer": {
                "name": self.customer.name if self.customer else None,
                "tax_id": self.customer.tax_id if self.customer else None,
            },
            "currency": self.currency,
            "lines": [
                {
                    "description": ln.description,
                    "quantity": decimal_text(ln.quantity),
                    "unit_price": decimal_text(ln.unit_price),
                    "discount_pct": decimal_text(ln.discount_pct) if ln.discount_pct is not None else None,
                    "vat_rate": decimal_text(ln.vat_rate),
                    "amount": decimal_text(ln.amount),
                }
                for ln in self.lines
            ],
            "tax_breakdown": [
                {
                    "vat_rate": decimal_text(r.vat_rate),
                    "base": decimal_text(r.base),
                    "vat_amount": decimal_text(r.vat_amount),
                    "surcharge_rate": decimal_text(r.surcharge_rate) if r.surcharge_rate is not None else None,
                    "surcharge_amount": decimal_text(r.surcharge_amount) if r.surcharge_amount is not None else None,
                }
                for r in t.tax_rows
            ],
            "withholding": {
                "rate": decimal_text(self.withholding_rate) if self.withholding_rate is not None else None,
                "amount": decimal_text(t.withholding_amount) if t.withholding_amount is not None else None,
            },
            "supplied_expenses": decimal_text(t.supplied_total) if t.supplied_total is not None else None,
            "other_charges": decimal_text(t.other_total) if t.other_total is not None else None,
            "total": decimal_text(t.total),
            # only a printed regime legend fills it; the zero VAT rate stays either way
            "regime_notes": None if "regime_notes" in self.unprinted else REGIME_NOTES.get(self.regime),
        }

    def with_descriptions(self, descriptions: list[str]) -> "Document":
        lines = tuple(dataclasses.replace(ln, description=d) for ln, d in zip(self.lines, descriptions, strict=True))
        return dataclasses.replace(self, lines=lines)


@cache
def _sector_catalog() -> dict:
    return yaml.safe_load(SECTORS_PATH.read_text(encoding="utf-8"))


def load_sectors() -> dict:
    """The sector catalog under the active distribution profile."""
    return merge_sectors(_sector_catalog())


def expected_ticket_share() -> float:
    sectors = load_sectors()
    total = sum(s["weight"] for s in sectors.values())
    return sum(s["weight"] * s["ticket_prob"] for s in sectors.values()) / total


def _weighted(rng: random.Random, weights: dict[str, float]) -> str:
    keys = sorted(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def _company_letter(name: str) -> str:
    return next((letter for form, letter in COMPANY_FORM_LETTERS if form in name), "B")


def _spanish_party(
    rng: random.Random, fake: Faker, name: str, tax_id: str, company: bool, brand: str | None = None
) -> Party:
    """A Spanish party whose town, postcode, phone prefix and e-mail domain (from ``brand`` when it has one)
    agree."""
    place = build_locality(rng)
    address = build_address(rng, fake, place, company)
    phone = None
    if rng.random() < (0.9 if company else 0.6):
        phone = build_phone(rng, place, mobile=rng.random() < (0.25 if company else 0.85))
    return Party(name, tax_id, company, address, phone, build_email(rng, brand or name, company), brand)


@cache
def _foreign_faker(locale: str) -> Faker:
    return Faker(locale)


def _activity(rng: random.Random, sector: str) -> str | None:
    """A catalog activity billing under ``sector``, for ``catalog_activity`` of the documents of a sector that has
    any; None otherwise."""
    activities = load_catalog("activities")
    names = sorted(name for name, entry in activities.items() if entry["sector"] == sector)
    if not names or rng.random() >= probability("catalog_activity"):
        return None
    return rng.choice(names)


def _build_party(
    rng: random.Random,
    fake: Faker,
    kind: str,
    sector: str,
    eu_country: str | None = None,
    activity: str | None = None,
) -> Party:
    if eu_country is not None:
        foreign = _foreign_faker(EU_LOCALES[eu_country])
        foreign.seed_instance(rng.randrange(2**31))
        name = foreign.company()
        address = (foreign.street_address(), f"{foreign.postcode()} {foreign.city()}", EU_COUNTRY_NAMES[eu_country])
        return Party(name, build_eu_vat(rng, eu_country), True, address, None, build_email(rng, name, True))
    if kind == "company" and activity is not None:
        entry = load_catalog("activities")[activity]
        name = with_legal_form(rng, rng.choice(entry["legal_names"]))
        brand = rng.choice(entry["brands"]) if rng.random() < ACTIVITY_BRAND_PROB else None
        return _spanish_party(rng, fake, name, build_cif(rng, _company_letter(name)), True, brand)
    if kind == "company":
        brand = None
        if sector in SINGLE_TRIP_SECTORS or rng.random() < probability("trade_name"):
            name, brand = build_trade_name(rng, sector, fake)
        else:
            name = fake.company()
        return _spanish_party(rng, fake, name, build_cif(rng, _company_letter(name)), True, brand)
    name = f"{fake.first_name()} {fake.last_name()} {fake.last_name()}"
    tax_id = build_nie(rng) if rng.random() < 0.1 else build_dni(rng)
    return _spanish_party(rng, fake, name, tax_id, False)


def _foreign_party(rng: random.Random, currency: str) -> Party:
    """A company outside Spain billing in ``currency``, with its identifier as labelled and as printed."""
    options, weights = zip(*FOREIGN_ISSUERS[currency], strict=True)
    scheme, locale, country, tld = rng.choices(options, weights=weights)[0]
    foreign = _foreign_faker(locale)
    foreign.seed_instance(rng.randrange(2**31))
    name = foreign.company()
    if locale == "en_US":
        town = f"{foreign.city()}, {foreign.state_abbr()} {foreign.zipcode()}"
    else:
        town = (
            f"{foreign.city()} {foreign.postcode()}" if locale == "en_GB" else f"{foreign.postcode()} {foreign.city()}"
        )
    tax_id, printed = build_foreign_tax_id(rng, scheme)
    domain = build_email(rng, name, True).split("@")[1].rsplit(".", 1)[0]
    email = f"{rng.choice(FOREIGN_MAILBOXES)}@{domain}.{tld}"
    return Party(name, tax_id, True, (foreign.street_address(), town, country), None, email, None, printed)


def _other_charges(rng: random.Random, sector: str) -> tuple[tuple[str, Decimal], ...]:
    options = [c for c in OTHER_CHARGES if c[0] != "Propina" or sector == "hosteleria"]
    description, lo, hi = rng.choice(options)
    return ((description, Decimal(f"{rng.uniform(lo, hi):.2f}")),)


def _invoice_number(rng: random.Random, year: int, rectificativa: bool, ticket: bool) -> str:
    n = rng.randint(1, 99999 if ticket else 4999)
    if rectificativa:
        return rng.choice((f"R{year}-{n:04d}", f"RECT-{year}/{n:03d}", f"R-{n:05d}", f"FR{year % 100:02d}-{n:04d}"))
    if ticket:
        return rng.choice(
            (f"T{rng.randint(1, 9):03d}-{year}-{n:06d}", f"{rng.randint(1, 40):04d}/{n:06d}", f"S{n:07d}")
        )
    return rng.choice(
        (
            f"F{year}-{n:06d}",
            f"{year}/{n:04d}",
            f"A-{n:04d}",
            f"FV{year % 100:02d}-{n:05d}",
            f"{n:07d}",
            f"{year}-{n:03d}",
        )
    )


def _price(rng: random.Random, lo: float, hi: float, places: int, ticket: bool) -> Decimal:
    value = rng.uniform(lo, hi)
    if ticket and places == 2 and rng.random() < 0.6:
        cents = rng.choice((0.95, 0.99, 0.49, 0.50, 0.25, 0.75))
        value = max(int(value) + cents, 0.1)
    elif places == 2 and hi >= 40 and rng.random() < 0.5:
        value = round(value)
    return Decimal(f"{value:.{places}f}")


def _scaled_to_large_total(rng: random.Random, inputs: list[LineInput], scale_quantities: bool) -> list[LineInput]:
    """``inputs`` scaled so the net subtotal lands between 1,000 and 600,000, when it is below; with
    ``scale_quantities`` a whole quantity takes about the square root of the factor (a bigger order), the price the
    rest."""
    target = Decimal(f"{10 ** rng.uniform(3, 5.78):.2f}")
    net = sum((abs(i.quantity) * i.unit_price for i in inputs), Decimal(0))
    if net <= 0 or net >= target:
        return inputs
    factor = target / net
    scaled = []
    for i in inputs:
        quantity = i.quantity
        if scale_quantities and quantity == quantity.to_integral_value() and quantity != 0:
            quantity = quantity * max(int(factor.sqrt() * Decimal(rng.uniform(0.5, 1.5))), 1)
        price = round_cents(i.unit_price * factor * i.quantity / quantity)
        scaled.append(dataclasses.replace(i, quantity=quantity, unit_price=max(price, Decimal("0.01"))))
    return scaled


def _line_count(rng: random.Random, lo: int, hi: int, multipage: bool, ticket: bool) -> int:
    if multipage:
        return rng.randint(max(hi, 30), MAX_MULTIPAGE_LINES)
    if not ticket and rng.random() < probability("real_line_counts"):
        counts = list(REAL_LINE_COUNTS)
        n = rng.choices(counts, weights=[REAL_LINE_COUNTS[c] for c in counts])[0]
        return max(lo, n if n else rng.randint(9, MAX_LINES))
    if rng.random() < probability("long_tail_lines"):
        return rng.randint(hi, min(MAX_LINES, 3 * hi))
    n = lo
    while n < hi and rng.random() >= probability("line_count_stop"):
        n += 1
    return n


def _rectify(rng: random.Random, inputs: list[LineInput], mode: str, original_number: str) -> list[LineInput]:
    """Credit lines of a rectificativa: every original line negated (``full``), some of them, possibly for part of
    the quantity (``partial``), or one or two rebate lines on the original invoice (``rebate``)."""
    if mode == "full":
        return [dataclasses.replace(i, quantity=-i.quantity) for i in inputs]
    if mode == "partial":
        chosen = rng.sample(inputs, rng.randint(1, max(1, len(inputs) - 1))) if len(inputs) > 1 else inputs
        out = []
        for i in chosen:
            qty = i.quantity
            if qty == qty.to_integral_value() and qty > 1 and rng.random() < 0.5:
                qty = Decimal(rng.randint(1, int(qty) - 1))
            out.append(dataclasses.replace(i, quantity=-qty))
        return out
    vat = inputs[0].vat_rate
    return [
        LineInput(
            f"{reason} s/ factura {original_number}", Decimal(-1), Decimal(f"{rng.uniform(15, 900):.2f}"), None, vat
        )
        for reason in rng.sample(REBATE_REASONS, rng.randint(1, 2))
    ]


def _document_codes(rng: random.Random, n_lines: int) -> dict:
    """Opaque per-document codes some layouts print (platform reference, verification code, signature, QR cells,
    POS operation and authorization numbers, card digits, item codes), so no layout repeats constant text."""
    return {
        "reference": f"ES-{rng.randrange(10**8):08d}",
        "verification": f"{rng.getrandbits(16):04X}-{rng.getrandbits(16):04X}",
        "signature": f"{rng.getrandbits(128):032X}",
        "qr_cells": [rng.random() < 0.45 for _ in range(QR_CELLS)],
        "operation": f"{rng.randrange(10**8):08d}",
        "authorization": f"{rng.randrange(10**6):06d}",
        "card_last4": f"{rng.randrange(10**4):04d}",
        "time": f"{rng.randint(7, 22):02d}:{rng.randrange(60):02d}",
        "pump": rng.randint(1, 16),
        "table": rng.randint(1, 30),
        "covers": rng.randint(1, 8),
        "item_codes": [f"{rng.randrange(10**6):06d}" for _ in range(n_lines)],
    }


def _billed_period(rng: random.Random, issue: dt.date) -> tuple[dt.date, dt.date]:
    """The previous calendar month, or the issue month up to the issue date."""
    if rng.random() < 0.5 and issue.day > 1:
        return issue.replace(day=1), issue
    end = issue.replace(day=1) - dt.timedelta(days=1)
    return end.replace(day=1), end


def _references(rng: random.Random, issue: dt.date, n_lines: int) -> dict:
    """Numbers and dates printed near the key fields that are not label fields: order, delivery note, customer
    code, an IBAN, and the order, delivery and billed-period dates."""
    iban = f"ES{rng.randint(10, 99)}{rng.randrange(10**20):020d}"
    return {
        "order": rng.choice((f"PED-{rng.randint(1000, 99999)}", f"{issue.year}/P{rng.randint(100, 9999)}")),
        "delivery_note": rng.choice(
            (f"ALB-{rng.randint(10000, 999999)}", f"A{issue.year % 100:02d}-{rng.randint(1, 9999):04d}")
        ),
        "customer_code": f"{rng.choice(('CLI', 'C', 'CL'))}{rng.randint(100, 99999):05d}",
        "iban": " ".join(iban[i : i + 4] for i in range(0, 24, 4)),
        "delivery_date": issue - dt.timedelta(days=rng.randint(0, 20)),
        "print_date": issue + dt.timedelta(days=rng.choice((0, rng.randint(1, 60)))),
        "print_time": f"{rng.randint(8, 21):02d}:{rng.randrange(60):02d}",
        "payment_date": issue + dt.timedelta(days=rng.randint(-2, 45)),
        "order_date": issue - dt.timedelta(days=rng.randint(3, 45)),
        "period": _billed_period(rng, issue),
        "codes": _document_codes(rng, n_lines),
        "register": f"Tomo {rng.randint(1000, 45000)}, Folio {rng.randint(1, 220)}, Hoja {rng.randint(1000, 99999)}",
    }


def _long_description(rng: random.Random, description: str, issue_year: int) -> str:
    qualifier = rng.choice(DESCRIPTION_QUALIFIERS).format(
        n=rng.randint(10, 999), ref=f"PED-{rng.randint(1000, 99999)}", month=rng.choice(MONTH_NAMES), year=issue_year
    )
    return description + qualifier


def sample_document(rng: random.Random, fake: Faker) -> Document:
    """One document from the semantic seed's ``rng``; ``fake`` must already be seeded from it."""
    sectors = load_sectors()
    sector_name = rng.choices(sorted(sectors), weights=[sectors[k]["weight"] for k in sorted(sectors)])[0]
    sector = sectors[sector_name]
    activity = _activity(rng, sector_name)
    ticket = rng.random() < sector["ticket_prob"]
    nonfiscal = rng.random() < probability("no_factura")
    currency = "EUR"
    if not ticket and not nonfiscal and rng.random() < probability("foreign_currency"):
        currency = _weighted(rng, FOREIGN_CURRENCIES)

    regime = "simplificada" if ticket else _weighted(rng, sector["regimes"])
    if regime == "general" and not ticket and rng.random() < probability("no_sujeto"):
        regime = "no_sujeto"
    customer = None
    if currency == "EUR" and not ticket and not nonfiscal and rng.random() < probability("export"):
        regime = "export"
        customer = _foreign_party(rng, _weighted(rng, FOREIGN_CURRENCIES))
    if currency != "EUR":
        supplier = _foreign_party(rng, currency)
        regime = "reverse_charge" if rng.random() < probability("foreign_reverse_charge") else "foreign_zero"
        customer = _build_party(rng, fake, "company", rng.choice(sorted(sectors)))
    else:
        kind = "company" if ticket else _weighted(rng, sector["supplier"])
        supplier = _build_party(rng, fake, kind, sector_name, activity=activity)
    if not ticket and customer is None:
        if regime == "intracom":
            customer = _build_party(rng, fake, "company", sector_name, eu_country=rng.choice(EU_VAT_COUNTRIES))
        else:
            customer = _build_party(rng, fake, _weighted(rng, sector["customer"]), rng.choice(sorted(sectors)))

    span = (DATE_RANGE[1] - DATE_RANGE[0]).days
    issue = DATE_RANGE[0] + dt.timedelta(days=rng.randint(0, span))
    rectificativa = not ticket and currency == "EUR" and rng.random() < probability("rectificativa")
    mode = _weighted(rng, RECTIFICATIVA_MODES) if rectificativa else None
    multipage = (
        not ticket
        and not rectificativa
        and not nonfiscal
        and currency == "EUR"
        and rng.random() < probability("multipage")
    )
    lo, hi = sector["lines"] if currency == "EUR" else (1, 6)
    n_lines = 1 if sector_name in SINGLE_TRIP_SECTORS else _line_count(rng, lo, hi, multipage, ticket)
    if currency != "EUR":
        activity = None
        concepts = FOREIGN_CONCEPTS
    else:
        concepts = load_catalog("activities")[activity]["concepts"] if activity else sector["concepts"]
    picks = rng.sample(concepts, n_lines) if n_lines <= len(concepts) else rng.choices(concepts, k=n_lines)
    by_rate = {}
    for concept in concepts:
        by_rate.setdefault(concept[3], []).append(concept)
    mixed = 0
    if not ticket and len(by_rate) > 1:
        if regime == "recargo" and rng.random() < probability("recargo_mixed_rates"):
            mixed = len(by_rate)  # a row per rate and surcharge
        elif n_lines > 1 and rng.random() < probability("mixed_rates"):
            mixed = min(n_lines, len(by_rate))
    if mixed:  # one concept of each of ``mixed`` VAT rates the sector sells, so the VAT table carries their rows
        first = [rng.choice(group) for group in rng.sample(list(by_rate.values()), mixed)]
        picks = first + picks[: max(n_lines - mixed, 0)]
        rng.shuffle(picks)
        n_lines = len(picks)
    # service invoices that print only concept and amount (and maybe the rate): the label reads quantity 1 and the
    # amount as unit price, with the document's single VAT rate when no rate column is printed
    amount_only = (
        not ticket
        and not rectificativa
        and not multipage
        and currency == "EUR"
        and rng.random() < probability("amount_only_lines")
    )
    unprinted_lines = set()
    if amount_only:
        unprinted_lines = {"lines.quantity", "lines.unit_price"}
        if rng.random() < 0.5:
            unprinted_lines.add("lines.vat_rate")
    line_discounts = not ticket and not amount_only and rng.random() < probability("line_discount_doc")
    long_descriptions = not ticket and currency == "EUR" and rng.random() < 0.5
    inputs = []
    for concept in picks:
        description, p_lo, p_hi, vat, qty_kind = concept[:5]
        places = concept[5] if len(concept) > 5 else 2
        description = description.replace("{n}", str(rng.randint(1, 14)))
        if long_descriptions and rng.random() < 2 * probability("long_description"):
            description = _long_description(rng, description, issue.year)
        quantity = Decimal(1) if amount_only else QUANTITY_KINDS[qty_kind](rng)
        if amount_only and "lines.vat_rate" in unprinted_lines and inputs:
            vat = inputs[0].vat_rate
        if ticket and qty_kind == "kg":
            quantity = Decimal(f"{rng.uniform(0.15, TICKET_MAX_KG):.3f}")
        elif not ticket and not amount_only and rng.random() < 0.03 and qty_kind.startswith("units"):
            quantity *= 10
        discount = Decimal(rng.choice(DISCOUNT_CHOICES)) if line_discounts and rng.random() < 0.5 else None
        vat_rate = Decimal(0) if regime in ZERO_VAT_REGIMES else Decimal(str(vat))
        price = _price(rng, p_lo, p_hi, places, ticket)
        if amount_only:  # the whole line's amount, as a service invoice bills it
            price = max(round_cents(QUANTITY_KINDS[qty_kind](rng) * price), Decimal("0.50"))
        inputs.append(LineInput(description, quantity, price, discount, vat_rate))

    large = probability("large_amounts")
    if not ticket and large > 0 and rng.random() < large:
        inputs = _scaled_to_large_total(rng, inputs, scale_quantities=not amount_only)

    original = None
    if rectificativa:
        original = (_invoice_number(rng, issue.year, False, False), issue - dt.timedelta(days=rng.randint(3, 120)))
        inputs = _rectify(rng, inputs, mode, original[0])

    combo = regime == "irpf" and rng.random() < probability("combo") and not rectificativa
    global_discount = None
    if not ticket and rng.random() < (0.6 if combo else probability("global_discount")):
        global_discount = Decimal(rng.choice(GLOBAL_DISCOUNT_CHOICES))
    vat_rounding = (
        "line"
        if global_discount is None and not ticket and rng.random() < probability("line_vat_rounding")
        else "total"
    )
    withholding_rate = Decimal(rng.choice(sector["withholding_rates"])) if regime == "irpf" else None
    other = ()
    if not ticket and not rectificativa and currency == "EUR" and rng.random() < probability("other_charges"):
        other = _other_charges(rng, sector_name)
    elif ticket and sector_name == "hosteleria" and rng.random() < probability("ticket_tip"):
        other = (("Propina", Decimal(rng.choice(("0.50", "1.00", "1.50", "2.00", "3.00", "5.00")))),)
    supplied = ()
    supplied_cfg = sector.get("supplied")
    if (
        supplied_cfg
        and not rectificativa
        and currency == "EUR"
        and rng.random() < (0.8 if combo else supplied_cfg["prob"])
    ):
        k = rng.randint(1, 2)
        supplied = tuple(
            (desc, Decimal(f"{rng.uniform(5, 320):.2f}")) for desc in rng.sample(supplied_cfg["items"], k)
        )

    totals = compute_totals(
        inputs,
        prices_include_vat=ticket,
        vat_rounding=vat_rounding,
        global_discount_pct=global_discount,
        surcharge=regime == "recargo",
        withholding_rate=withholding_rate,
        supplied_expenses=[amount for _, amount in supplied],
        other_charges=tuple(amount for _, amount in other),
    )
    lines = tuple(
        Line(i.description, i.quantity, i.unit_price, i.discount_pct, i.vat_rate, a)
        for i, a in zip(inputs, totals.line_amounts, strict=True)
    )

    payment_method = rng.choice(TICKET_PAYMENTS if ticket else PAYMENT_METHODS)
    if ticket and other and rng.random() < 0.8:  # tips are mostly left on the card
        payment_method = rng.choice(("Tarjeta", "Tarjeta contactless"))
    due = None if ticket else issue + dt.timedelta(days=rng.choice(DUE_DAYS.get(payment_method, DEFAULT_DUE_DAYS)))
    legends = (rng.choice(REGIME_LEGENDS[regime]),) if regime in REGIME_LEGENDS else ()
    if regime == "foreign_zero" and rng.random() >= probability("foreign_zero_legend"):
        legends = ()
        unprinted_lines.add("regime_notes")
    hidden = probability("foreign_vat_hidden")
    if regime in HIDDEN_VAT_REGIMES and hidden > 0 and rng.random() < hidden:
        unprinted_lines |= {"lines.vat_rate", "tax_breakdown"}  # no VAT column, row or summary: the label reads 0
    unprinted = frozenset(unprinted_lines)
    if ticket and rng.random() < probability("ticket_unprinted_ids"):
        unprinted = frozenset(rng.choices(TICKET_UNPRINTED, weights=(0.5, 0.3, 0.2))[0])
    doc = Document(
        sector=sector_name,
        regime=regime,
        document_type="factura_simplificada" if ticket else ("rectificativa" if rectificativa else "factura"),
        invoice_number=_invoice_number(rng, issue.year, rectificativa, ticket),
        issue_date=issue,
        due_date=due,
        supplier=supplier,
        customer=customer,
        lines=lines,
        totals=totals,
        prices_include_vat=ticket,
        vat_rounding=vat_rounding,
        global_discount_pct=global_discount,
        withholding_rate=withholding_rate,
        supplied=supplied,
        payment_method=payment_method,
        legends=legends,
        rectifies=original,
        rectification_mode=mode,
        multipage=multipage,
        currency=currency,
        other_charges=other,
        activity=activity,
        unprinted=unprinted,
        extra=_references(rng, issue, len(lines)),
    )
    if not nonfiscal:
        return doc
    subtype = _weighted(rng, NONFISCAL_WEIGHTS)
    doc.extra["nonfiscal"] = build_nonfiscal(rng, fake, subtype, doc)
    return dataclasses.replace(doc, document_type="no_factura")
