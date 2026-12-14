"""Content of documents that are not invoices (``no_factura``): payslips, delivery notes without prices, card
vouchers, proformas, quotes, bank statements, membership-fee, payment and toll receipts. Each is drawn on top of an invoice-like
``Document`` so its parties, lines and dates stay coherent; every name is Faker's or coined, never a real entity."""

import calendar
import datetime as dt
import random
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from faker import Faker

from invoice_vlm.gen.arithmetic import LineInput, compute_totals, round_cents
from invoice_vlm.gen.formats import MONTHS_ES
from invoice_vlm.gen.geography import build_address, build_locality, build_phone
from invoice_vlm.gen.tax_ids import build_cif, build_dni, build_nie
from invoice_vlm.gen.trade_names import build_trade_name, load_trade_names

if TYPE_CHECKING:  # semantic imports this module at load time
    from invoice_vlm.gen.semantic import Document

NONFISCAL_WEIGHTS = {
    "nomina": 0.18,
    "albaran": 0.4,  # unpriced delivery notes outnumber the priced ones labelled factura
    "voucher_tpv": 0.14,
    "proforma": 0.14,
    "presupuesto": 0.16,
    "extracto": 0.12,
    "recibo_cuota": 0.1,
    "justificante_pago": 0.08,  # a payment receipt that cites the invoice it settles
    "justificante_peaje": 0.05,  # a toll receipt that prints no simplified-invoice wording
}
MAX_LISTED_LINES = 25
MAX_MOVEMENTS = 25
PAYSLIP_CATEGORIES = (
    ("Oficial de 1ª", 8), ("Oficial de 2ª", 9), ("Auxiliar administrativo/a", 7), ("Técnico/a", 2),
    ("Peón", 10), ("Dependiente/a", 7), ("Camarero/a", 8), ("Ayudante de cocina", 10), ("Programador/a", 2),
    ("Jefe/a de equipo", 3), ("Administrativo/a", 5), ("Conductor/a", 8), ("Comercial", 5), ("Limpiador/a", 10),
)  # fmt: skip
PAYSLIP_COMPLEMENTS = ("Plus convenio", "Complemento de puesto", "Plus de productividad", "Plus de nocturnidad",
                       "Complemento personal", "Plus de asistencia")  # fmt: skip
# Worker shares of Social Security contributions (%); MEI is the intergenerational equity mechanism by year.
COMMON_RATE = Decimal("4.70")
UNEMPLOYMENT_RATES = (Decimal("1.55"), Decimal("1.60"))
TRAINING_RATE = Decimal("0.10")
MEI_RATES = {2024: Decimal("0.12"), 2025: Decimal("0.13"), 2026: Decimal("0.15")}
EMPLOYER_RATES = (("Contingencias comunes", Decimal("23.60")), ("AT y EP", Decimal("1.50")),
                  ("Desempleo", Decimal("5.50")), ("Formación profesional", Decimal("0.60")),
                  ("FOGASA", Decimal("0.20")))  # fmt: skip
VOUCHER_CARD_TYPES = ("DÉBITO", "CRÉDITO", "DEBIT", "CREDIT", "PREPAGO")
SECTORS_PATH = Path(__file__).with_name("sectors.yaml")
# Sectors whose concepts are goods a delivery note can list, and how each quantity kind is counted and printed.
DELIVERY_SECTORS = ("comercio_minorista", "supermercado", "construccion")
DELIVERY_KINDS = {
    "units_small": ((1, 12), 0, None),
    "units_mid": ((1, 48), 0, None),
    "units_big": ((5, 200), 0, None),
    "kg": ((0.5, 60), 3, "kg"),
    "m3": ((1, 14), 1, "m³"),
}
DELIVERY_UNITS = ("ud", "uds.", "caja", "paq.", "ud.", "u")
BANK_PATTERNS = ("Banca {c}", "Caja {c}", "{c} Banco", "Banco {c}", "{c} Caja Popular", "Entidad {c}")
MOVEMENT_KINDS = {"receipt": 22, "transfer_in": 9, "transfer_out": 8, "card": 30, "atm": 8, "fee": 4, "invoice": 6,
                  "cash_in": 3, "savings": 4, "refund": 10}  # fmt: skip
UTILITY_RECEIPTS = ("SUMINISTRO ELECTRICO", "SEGURO HOGAR", "TELEFONIA E INTERNET", "AGUA", "GAS NATURAL",
                    "SEGURO AUTOMOVIL", "COMUNIDAD PROPIETARIOS", "CUOTA GIMNASIO", "SEGURO SALUD")  # fmt: skip
FEE_ISSUERS = (
    ("Asociación Cultural {place}", "G"), ("Club Deportivo {place}", "G"), ("Asociación de Vecinos {place}", "G"),
    ("Peña Recreativa {place}", "G"), ("Club de Tenis {place}", "G"), ("AMPA Colegio {surname}", "G"),
    ("Comunidad de Propietarios {street}", "H"), ("Centro Deportivo {coined}", "B"), ("Gimnasio {coined}", "B"),
)  # fmt: skip
FEE_PERIODS = {"mensual": 6, "trimestral": 3, "anual": 1}
FEE_EXTRAS = ("Derrama extraordinaria", "Seguro de actividad", "Fondo de reserva", "Matrícula", "Material")
QUOTE_VALIDITY_DAYS = (15, 30, 30, 60, 90)
PROFORMA_PURPOSES = ("Pago anticipado", "Trámite de importación", "Solicitud de financiación", "Reserva de pedido")


def _month_bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _person(rng: random.Random, fake: Faker) -> dict:
    """A private person with a NIF and a home address."""
    place = build_locality(rng)
    tax_id = build_nie(rng) if rng.random() < 0.1 else build_dni(rng)
    return {
        "name": f"{fake.first_name()} {fake.last_name()} {fake.last_name()}",
        "tax_id": tax_id,
        "address_lines": list(build_address(rng, fake, place, False)),
    }


def _iban(rng: random.Random) -> str:
    """A Spanish IBAN with correct check digits, grouped by four."""
    bban = f"{rng.randrange(10**20):020d}"
    check = 98 - int(bban + "142800") % 97  # "ES" -> 1428, then "00"
    raw = f"ES{check:02d}{bban}"
    return " ".join(raw[i : i + 4] for i in range(0, 24, 4))


def _coined(rng: random.Random) -> str:
    coined = load_trade_names()["coined"]
    return rng.choice(coined["heads"]) + rng.choice(coined["tails"])


@cache
def _delivery_concepts() -> tuple[tuple[str, str, str], ...]:
    """(sector, description, quantity kind) of every goods concept a delivery note can list."""
    sectors = yaml.safe_load(SECTORS_PATH.read_text(encoding="utf-8"))
    return tuple(
        (name, concept[0], concept[4])
        for name in DELIVERY_SECTORS
        for concept in sectors[name]["concepts"]
        if concept[4] in DELIVERY_KINDS
    )


def _nomina(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    period = _month_bounds(doc.issue_date.replace(day=1) - dt.timedelta(days=1))
    category, group = rng.choice(PAYSLIP_CATEGORIES)
    base_salary = Decimal(f"{rng.uniform(1100, 2900):.2f}")
    earnings = [{"concept": "Salario base", "units": Decimal(30), "price": round_cents(base_salary / 30),
                 "amount": round_cents(base_salary / 30) * 30, "salarial": True}]  # fmt: skip
    for concept in rng.sample(PAYSLIP_COMPLEMENTS, rng.randint(0, 2)):
        earnings.append({"concept": concept, "units": None, "price": None,
                         "amount": Decimal(f"{rng.uniform(40, 420):.2f}"), "salarial": True})  # fmt: skip
    hire_date = period[0] - dt.timedelta(days=rng.randint(60, 9000))
    if (period[0] - hire_date).days > 3 * 365:
        trienios = (period[0] - hire_date).days // (3 * 365)
        price = Decimal(f"{rng.uniform(18, 45):.2f}")
        earnings.append({"concept": "Antigüedad", "units": Decimal(trienios), "price": price,
                         "amount": price * trienios, "salarial": True})  # fmt: skip
    overtime = Decimal(0)
    if rng.random() < 0.25:
        hours, price = rng.randint(2, 15), Decimal(f"{rng.uniform(12, 22):.2f}")
        overtime = price * hours
        earnings.append({"concept": "Horas extraordinarias", "units": Decimal(hours), "price": price,
                         "amount": overtime, "salarial": True})  # fmt: skip
    regular = sum((e["amount"] for e in earnings if e["concept"] != "Horas extraordinarias"), Decimal(0))
    prorated_bonus = round_cents(regular * 2 / 12) if rng.random() < 0.5 else Decimal(0)
    if prorated_bonus:
        earnings.append({"concept": "Prorrata pagas extraordinarias", "units": None, "price": None,
                         "amount": prorated_bonus, "salarial": True})  # fmt: skip
    for concept, lo, hi in (("Plus transporte", 30, 140), ("Dietas", 20, 180)):
        if rng.random() < 0.45:
            earnings.append({"concept": concept, "units": None, "price": None,
                             "amount": Decimal(f"{rng.uniform(lo, hi):.2f}"), "salarial": False})  # fmt: skip
    total_earnings = sum((e["amount"] for e in earnings), Decimal(0))

    contribution_base = regular + (prorated_bonus or round_cents(regular * 2 / 12))
    irpf_base = sum((e["amount"] for e in earnings if e["salarial"]), Decimal(0))
    irpf_rate = Decimal(rng.choice((2, 4, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21))) + Decimal(
        rng.choice(("0", "0", "0.5"))
    )
    mei_rate = MEI_RATES[min(max(period[0].year, min(MEI_RATES)), max(MEI_RATES))]
    rates = [("Contingencias comunes", COMMON_RATE, contribution_base),
             ("MEI", mei_rate, contribution_base),
             ("Desempleo", rng.choice(UNEMPLOYMENT_RATES), contribution_base),
             ("Formación profesional", TRAINING_RATE, contribution_base)]  # fmt: skip
    if overtime:
        rates.append(("Horas extraordinarias", COMMON_RATE, overtime))
    rates.append(("Retención IRPF", irpf_rate, irpf_base))
    deductions = [{"concept": c, "rate": r, "base": b, "amount": round_cents(b * r / 100)} for c, r, b in rates]
    if rng.random() < 0.12:
        deductions.append({"concept": "Anticipos", "rate": None, "base": None,
                           "amount": Decimal(rng.choice((100, 150, 200, 300)))})  # fmt: skip
    total_deductions = sum((x["amount"] for x in deductions), Decimal(0))
    employer = [
        {"concept": c, "rate": r, "base": contribution_base, "amount": round_cents(contribution_base * r / 100)}
        for c, r in EMPLOYER_RATES
    ]
    return {
        "employer": {"ccc": f"{rng.randint(1, 52):02d}/{rng.randrange(10**7):07d}/{rng.randint(10, 99)}"},
        "employee": {
            **_person(rng, fake),
            "ss_number": f"{rng.randint(1, 52):02d} {rng.randrange(10**8):08d} {rng.randint(10, 99)}",
            "category": category,
            "group": group,
            "hire_date": hire_date,
            "contract": rng.choice(("Indefinido", "Indefinido tiempo completo", "Temporal", "Fijo discontinuo")),
            "code": f"{rng.randint(1, 9999):04d}",
        },
        "period_start": period[0],
        "period_end": period[1],
        "period_label": f"{MONTHS_ES[period[0].month - 1].capitalize()} {period[0].year}",
        "days": 30,
        "earnings": earnings,
        "deductions": deductions,
        "total_earnings": total_earnings,
        "total_deductions": total_deductions,
        "net_pay": total_earnings - total_deductions,
        "irpf_rate": irpf_rate,
        "bases": {"contribution": contribution_base, "overtime": overtime, "irpf": irpf_base},
        "employer_contributions": employer,
        "employer_total": sum((x["amount"] for x in employer), Decimal(0)),
        "iban": _iban(rng),
        "pay_date": period[1],
    }


def _albaran(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    """Goods only: services cannot be delivered, so the lines come from the document's sector when it sells goods
    and from another goods sector otherwise, with no price anywhere."""
    concepts = _delivery_concepts()
    own = [c for c in concepts if c[0] == doc.sector]
    pool = own or [c for c in concepts if c[0] == rng.choice(DELIVERY_SECTORS)]
    n_lines = min(len(doc.lines), MAX_LISTED_LINES, len(pool))
    count_unit = rng.choice(DELIVERY_UNITS)
    lines = []
    for _, description, kind in rng.sample(pool, n_lines):
        (lo, hi), places, unit = DELIVERY_KINDS[kind]
        quantity = Decimal(rng.randint(lo, hi)) if places == 0 else Decimal(f"{rng.uniform(lo, hi):.{places}f}")
        lines.append(
            {
                "code": f"{rng.randrange(10**6):06d}",
                "description": description.replace("{n}", str(rng.randint(1, 14))),
                "quantity": quantity,
                "unit": unit or count_unit,
                "lot": f"L{rng.randrange(10**5):05d}" if rng.random() < 0.3 else None,
            }
        )
    recipient = doc.customer
    delivery_place = build_locality(rng)
    return {
        "number": doc.extra["delivery_note"],
        "date": doc.extra["delivery_date"],
        "order": doc.extra["order"],
        "order_date": doc.extra["order_date"],
        "recipient": (
            {"name": recipient.name, "tax_id": recipient.tax_id, "address_lines": list(recipient.address_lines)}
            if recipient is not None
            else _person(rng, fake)
        ),
        "delivery_address": list(build_address(rng, fake, delivery_place, True)),
        "lines": lines,
        "packages": rng.randint(1, max(2, len(lines))),
        "weight_kg": Decimal(f"{rng.uniform(2, 800):.1f}"),
        "carrier": rng.choice((f"Transportes {fake.last_name()}", f"{fake.last_name()} Logística", "Medios propios")),
        "plate": f"{rng.randrange(10**4):04d} {''.join(rng.choices('BCDFGHJKLMNPRSTVWXYZ', k=3))}",
        "receiver": f"{fake.first_name()} {fake.last_name()}",
        "receiver_id": build_dni(rng),
        "time": doc.extra["codes"]["time"],
    }


def _voucher_tpv(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    amount = abs(doc.totals.total)
    return {
        "merchant_id": f"{rng.randrange(10**9):09d}",
        "terminal": f"{rng.randrange(10**8):08d}",
        "date": doc.issue_date,
        "time": doc.extra["codes"]["time"],
        "operation": rng.choices(("VENTA", "COMPRA", "PAGO", "DEVOLUCIÓN", "ABONO"), weights=(25, 25, 25, 10, 15))[0],
        "card_type": rng.choice(VOUCHER_CARD_TYPES),
        "card_mask": rng.choice(("**** **** **** {}", "************{}", "XXXX XXXX XXXX {}")).format(
            doc.extra["codes"]["card_last4"]
        ),
        "expiry_masked": rng.random() < 0.5,
        "aid": f"A0000{rng.randrange(10**9):09d}",
        "arc": "00",
        "entry": rng.choice(("contactless", "chip", "chip")),
        "pin_verified": rng.random() < 0.5,
        "authorization": doc.extra["codes"]["authorization"],
        "reference": doc.extra["codes"]["operation"],
        "session": f"{rng.randint(1, 999):03d}",
        "amount": amount,
        "copy": rng.choice(("cliente", "comercio")),
        "entity": rng.choice(BANK_PATTERNS).format(c=_coined(rng)),
    }


def _priced(doc: "Document") -> dict:
    """Capped priced lines with net prices and their recomputed VAT breakdown and total."""
    inputs = [
        LineInput(ln.description, abs(ln.quantity), ln.unit_price, ln.discount_pct, ln.vat_rate)
        for ln in doc.lines[:MAX_LISTED_LINES]
    ]
    totals = compute_totals(
        inputs,
        prices_include_vat=False,
        vat_rounding="total",
        global_discount_pct=None,
        surcharge=False,
        withholding_rate=None,
        supplied_expenses=[],
    )
    return {
        "lines": [
            {
                "description": i.description,
                "quantity": i.quantity,
                "unit_price": i.unit_price,
                "discount_pct": i.discount_pct,
                "vat_rate": i.vat_rate,
                "amount": a,
            }
            for i, a in zip(inputs, totals.line_amounts, strict=True)
        ],
        "tax_rows": [{"rate": r.vat_rate, "base": r.base, "vat": r.vat_amount} for r in totals.tax_rows],
        "subtotal": totals.subtotal,
        "vat_total": sum((r.vat_amount for r in totals.tax_rows), Decimal(0)),
        "total": totals.total,
    }


def _proforma(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    year = doc.issue_date.year
    n = rng.randint(1, 999)
    return {
        **_priced(doc),
        "number": rng.choice((f"PRO-{year}-{n:04d}", f"PF{year % 100:02d}/{n:03d}", f"P-{n:05d}")),
        "date": doc.issue_date,
        "valid_until": doc.issue_date + dt.timedelta(days=rng.choice(QUOTE_VALIDITY_DAYS)),
        "purpose": rng.choice(PROFORMA_PURPOSES),
        "iban": _iban(rng),
        "delivery_weeks": rng.randint(1, 8),
    }


def _presupuesto(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    year = doc.issue_date.year
    n = rng.randint(1, 1999)
    validity = rng.choice(QUOTE_VALIDITY_DAYS)
    priced = _priced(doc)
    advance_pct = Decimal(rng.choice((0, 0, 30, 40, 50)))
    return {
        **priced,
        "number": rng.choice((f"PRES-{year}-{n:04d}", f"P{year % 100:02d}/{n:04d}", f"{year}/{n:03d}-P")),
        "date": doc.issue_date,
        "validity_days": validity,
        "valid_until": doc.issue_date + dt.timedelta(days=validity),
        "advance_pct": advance_pct,
        "advance_amount": round_cents(priced["total"] * advance_pct / 100),
        "execution_weeks": rng.randint(1, 10),
        "contact": f"{fake.first_name()} {fake.last_name()}",
        "reference_label": rng.choice(("Obra", "Proyecto", "Ref.", "Asunto")),
        "reference": f"{doc.issue_date.year % 100:02d}-{rng.randint(10, 999):03d}",
    }


def _movement_concept(rng: random.Random, fake: Faker, kind: str, doc: "Document", card4: str) -> tuple[str, Decimal]:
    sectors = sorted(load_trade_names()["sectors"])
    if kind == "receipt":
        return f"RECIBO {rng.choice(UTILITY_RECEIPTS)}", -Decimal(f"{rng.uniform(15, 260):.2f}")
    if kind == "transfer_in":
        return f"TRANSF. DE {fake.first_name()} {fake.last_name()}".upper(), Decimal(f"{rng.uniform(20, 1800):.2f}")
    if kind == "transfer_out":
        return f"TRANSFERENCIA A {fake.first_name()} {fake.last_name()}".upper(), -Decimal(
            f"{rng.uniform(10, 900):.2f}"
        )
    if kind == "card":
        legal, brand = build_trade_name(rng, rng.choice(sectors), fake)
        return f"COMPRA TARJ. {card4} {(brand or legal).upper()}", -Decimal(f"{rng.uniform(3, 180):.2f}")
    if kind == "atm":
        return "RETIRADA EFECTIVO CAJERO", -Decimal(rng.choice((20, 40, 50, 60, 100, 150, 200)))
    if kind == "fee":
        return rng.choice(("COMISION MANTENIMIENTO", "COMISION ADMINISTRACION", "CUOTA TARJETA")), -Decimal(
            f"{rng.uniform(2, 36):.2f}"
        )
    if kind == "invoice":
        return f"PAGO FRA. {doc.invoice_number} {doc.supplier.name}".upper(), -abs(doc.totals.total)
    if kind == "refund":  # "abono" in its banking sense: money back, never a corrective invoice
        legal, brand = build_trade_name(rng, rng.choice(sectors), fake)
        return rng.choice(("ABONO DEVOLUCION COMPRA {}", "ABONO TARJ. {} DEVOLUCION", "ABONO TRANSF. {}")).format(
            (brand or legal).upper()
        ), Decimal(f"{rng.uniform(4, 240):.2f}")
    if kind == "cash_in":
        return "INGRESO EN EFECTIVO", Decimal(rng.choice((50, 100, 200, 300, 500)))
    return "TRASPASO A CUENTA AHORRO", -Decimal(rng.choice((50, 100, 150, 200, 300)))


def _extracto(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    start, end = _month_bounds(doc.issue_date)
    holder = doc.customer
    holder_dict = (
        {"name": holder.name, "tax_id": holder.tax_id, "address_lines": list(holder.address_lines)}
        if holder is not None
        else _person(rng, fake)
    )
    card4 = doc.extra["codes"]["card_last4"]
    n = rng.randint(8, MAX_MOVEMENTS)
    days = sorted(start + dt.timedelta(days=rng.randint(0, (end - start).days)) for _ in range(n))
    kinds = list(MOVEMENT_KINDS)
    weights = [MOVEMENT_KINDS[k] for k in kinds]
    payroll_day = rng.choice(days)
    balance = Decimal(f"{rng.uniform(150, 12000):.2f}")
    opening = balance
    movements = []
    for day in days:
        if day == payroll_day and not any(m["concept"].startswith("NOMINA") for m in movements):
            concept = f"NOMINA {MONTHS_ES[day.month - 1].upper()} {fake.company().upper()}"
            amount = Decimal(f"{rng.uniform(1000, 3200):.2f}")
        else:
            concept, amount = _movement_concept(rng, fake, rng.choices(kinds, weights=weights)[0], doc, card4)
        balance += amount
        value_day = day + dt.timedelta(days=rng.choice((0, 0, 0, 1, 2)))
        movements.append({"date": day, "value_date": value_day, "concept": concept, "amount": amount,
                          "balance": balance})  # fmt: skip
    iban = _iban(rng)
    masked = iban[:9] + " **** **** **** " + iban[-4:] if rng.random() < 0.4 else iban
    return {
        "entity": rng.choice(BANK_PATTERNS).format(c=_coined(rng)),
        "bic": "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ", k=4)) + "ESMM" + rng.choice(("XXX", "")),
        "branch": f"{rng.randrange(10**4):04d}",
        "holder": holder_dict,
        "account": masked,
        "product": rng.choice(
            ("Cuenta corriente", "Cuenta nómina", "Cuenta vivienda", "Cuenta online", "Cuenta de ahorro a la vista")
        ),
        "period_start": start,
        "period_end": end,
        "issue_date": end + dt.timedelta(days=rng.randint(1, 5)),
        "opening_balance": opening,
        "movements": movements,
        "closing_balance": balance,
        "total_in": sum((m["amount"] for m in movements if m["amount"] > 0), Decimal(0)),
        "total_out": sum((-m["amount"] for m in movements if m["amount"] < 0), Decimal(0)),
        "page": f"{rng.randint(1, 3)}",
    }


def _fee_period(issue: dt.date, periodicity: str) -> tuple[dt.date, dt.date, str]:
    if periodicity == "mensual":
        start, end = _month_bounds(issue)
        return start, end, f"{MONTHS_ES[issue.month - 1].capitalize()} {issue.year}"
    if periodicity == "trimestral":
        q = (issue.month - 1) // 3
        start = dt.date(issue.year, 3 * q + 1, 1)
        end = _month_bounds(dt.date(issue.year, 3 * q + 3, 1))[1]
        return start, end, f"{('1er', '2º', '3er', '4º')[q]} trimestre {issue.year}"
    return dt.date(issue.year, 1, 1), dt.date(issue.year, 12, 31), f"Año {issue.year}"


def _recibo_cuota(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    pattern, letter = rng.choice(FEE_ISSUERS)
    place = build_locality(rng)
    street, city = build_address(rng, fake, place, False)
    name = pattern.format(
        place=rng.choice(load_trade_names()["places"]),
        surname=fake.last_name(),
        street=street.split(",")[0],
        coined=_coined(rng),
    )
    periodicity = rng.choices(list(FEE_PERIODS), weights=list(FEE_PERIODS.values()))[0]
    start, end, label = _fee_period(doc.issue_date, periodicity)
    scale = {"mensual": 1, "trimestral": 3, "anual": 11}[periodicity]
    concept = rng.choice(("Cuota de socio", "Cuota ordinaria", "Cuota de comunidad", "Cuota de abonado"))
    items = [{"concept": f"{concept} {periodicity}", "amount": Decimal(f"{rng.uniform(8, 75) * scale:.2f}")}]
    for extra in rng.sample(FEE_EXTRAS, rng.choices((0, 1, 2), weights=(6, 3, 1))[0]):
        items.append({"concept": extra, "amount": Decimal(f"{rng.uniform(5, 120):.2f}")})
    return {
        "issuer": {
            "name": name,
            "tax_id": build_cif(rng, letter),
            "address_lines": [street, city],
            "phone": build_phone(rng, place, mobile=rng.random() < 0.4) if rng.random() < 0.6 else None,
        },
        "payer": _person(rng, fake),
        "member_number": f"{rng.randint(1, 4999):04d}",
        "number": f"{doc.issue_date.year}/{rng.randint(1, 9999):04d}",
        "date": doc.issue_date,
        "periodicity": periodicity,
        "period_start": start,
        "period_end": end,
        "period_label": label,
        "items": items,
        "total": sum((i["amount"] for i in items), Decimal(0)),
        "payment": rng.choice(("Domiciliación bancaria", "Efectivo", "Transferencia", "Tarjeta")),
        "signer_role": rng.choice(("El Tesorero", "La Tesorera", "El Administrador", "La Secretaria", "Recepción")),
        "iban": _iban(rng),
    }


def _justificante_pago(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    payer = (
        {"name": doc.customer.name, "tax_id": doc.customer.tax_id}
        if doc.customer is not None and doc.customer.tax_id_printed is None
        else _person(rng, fake)
    )
    amount = abs(doc.totals.total)
    partial = rng.random() < 0.2
    return {
        "number": f"{rng.choice(('JP', 'RC', 'REC', 'CP'))}-{doc.issue_date.year}-{rng.randint(1, 9999):04d}",
        "date": doc.issue_date + dt.timedelta(days=rng.choice((0, 0, 3, 15, 30, 45, 60))),
        "invoice_number": doc.invoice_number,
        "invoice_date": doc.issue_date,
        "invoice_total": amount,
        "amount": round_cents(amount * Decimal(rng.randint(20, 80)) / 100) if partial else amount,
        "partial": partial,
        "payer": payer,
        "method": rng.choice(("Transferencia bancaria", "Tarjeta", "Efectivo", "Bizum", "Domiciliación bancaria")),
        "reference": f"{rng.randrange(10**12):012d}",
    }


def _justificante_peaje(rng: random.Random, fake: Faker, doc: "Document") -> dict:
    entry = rng.randint(0, 23 * 60)
    stay = rng.randint(8, 150)
    return {
        "operator": {
            "name": f"Autopista {_coined(rng)}, {rng.choice(('S.A.', 'Concesionaria S.A.', 'S.A.U.'))}",
            "tax_id": build_cif(rng, "A"),
        },
        "plaza": f"{rng.choice(('Troncal', 'Barrera', 'Enlace', 'Salida'))} {rng.randint(1, 140)}",
        "lane": rng.randint(1, 14),
        "category": rng.choice(("Ligeros", "Pesados 1", "Pesados 2", "Cat. 1", "Cat. 2")),
        "number": f"{rng.randint(1, 99):02d}{rng.randrange(10**7):07d}",
        "date": doc.issue_date,
        "entry": f"{entry // 60:02d}:{entry % 60:02d}",
        "exit": f"{(entry + stay) // 60 % 24:02d}:{(entry + stay) % 60:02d}",
        "amount": Decimal(f"{rng.uniform(1.2, 28):.2f}"),
        "card_last4": doc.extra["codes"]["card_last4"],
        "method": rng.choice(("Tarjeta", "Efectivo", "Telepeaje", "Tarjeta contactless")),
    }


BUILDERS = {
    "nomina": _nomina,
    "albaran": _albaran,
    "voucher_tpv": _voucher_tpv,
    "proforma": _proforma,
    "presupuesto": _presupuesto,
    "extracto": _extracto,
    "recibo_cuota": _recibo_cuota,
    "justificante_pago": _justificante_pago,
    "justificante_peaje": _justificante_peaje,
}


def build_nonfiscal(rng: random.Random, fake: Faker, subtype: str, doc: "Document") -> dict:
    """``{"type": subtype, ...}``: the subtype's content drawn from ``rng`` and ``fake`` over ``doc``, dates as
    ``datetime.date`` and money as two-place ``Decimal``. Raises KeyError for an unknown subtype."""
    if subtype not in BUILDERS:
        raise KeyError(f"Unknown no_factura subtype {subtype!r}; choose one of {sorted(BUILDERS)}")
    return {"type": subtype, **BUILDERS[subtype](rng, fake, doc)}
