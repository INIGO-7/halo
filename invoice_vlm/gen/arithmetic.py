"""Invoice arithmetic in Decimal with ROUND_HALF_UP: line amounts, the VAT breakdown, withholding and the total.

VAT is either rounded once per rate on the base (``vat_rounding="total"``) or per line and summed (``"line"``), which
can leave the printed VAT a cent or two away from base x rate; the printed figures are the label either way.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
SURCHARGE_BY_VAT = {Decimal("21"): Decimal("5.2"), Decimal("10"): Decimal("1.4"), Decimal("4"): Decimal("0.5")}


def round_cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def decimal_text(value: Decimal) -> str:
    """Plain decimal text of a value, keeping its printed scale and never using an exponent."""
    return format(value, "f")


@dataclass(frozen=True)
class LineInput:
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal | None
    vat_rate: Decimal


@dataclass(frozen=True)
class TaxRow:
    vat_rate: Decimal
    base: Decimal
    vat_amount: Decimal
    surcharge_rate: Decimal | None
    surcharge_amount: Decimal | None
    gross: Decimal


@dataclass(frozen=True)
class Totals:
    line_amounts: tuple[Decimal, ...]
    subtotal: Decimal
    global_discount_amount: Decimal
    tax_rows: tuple[TaxRow, ...]
    withholding_base: Decimal
    withholding_amount: Decimal | None
    supplied_total: Decimal | None
    other_total: Decimal | None
    total: Decimal


def line_amount(line: LineInput) -> Decimal:
    gross = line.quantity * line.unit_price
    if line.discount_pct is not None:
        gross = gross * (HUNDRED - line.discount_pct) / HUNDRED
    return round_cents(gross)


def compute_totals(
    lines: list[LineInput],
    *,
    prices_include_vat: bool,
    vat_rounding: str,
    global_discount_pct: Decimal | None,
    surcharge: bool,
    withholding_rate: Decimal | None,
    supplied_expenses: list[Decimal],
    other_charges: tuple[Decimal, ...] = (),
) -> Totals:
    """Every printed figure of a document from its lines. VAT-inclusive prices (simplified invoices) split each rate's
    gross into base and VAT; global discounts and per-line VAT rounding apply only to VAT-exclusive prices."""
    if vat_rounding not in ("total", "line"):
        raise ValueError(f"vat_rounding must be 'total' or 'line', got {vat_rounding!r}")
    if prices_include_vat and (global_discount_pct is not None or surcharge or withholding_rate is not None):
        raise ValueError("VAT-inclusive prices carry no global discount, surcharge or withholding")
    if global_discount_pct is not None and vat_rounding == "line":
        raise ValueError("Per-line VAT rounding is undefined under a global discount")

    amounts = tuple(line_amount(line) for line in lines)
    rates = sorted({line.vat_rate for line in lines}, reverse=True)
    rows = []
    for rate in rates:
        rate_amounts = [a for a, line in zip(amounts, lines, strict=True) if line.vat_rate == rate]
        rate_sum = sum(rate_amounts, Decimal(0))
        if prices_include_vat:
            base = round_cents(rate_sum * HUNDRED / (HUNDRED + rate))
            vat = rate_sum - base
        else:
            base = rate_sum
            if global_discount_pct is not None:
                base = round_cents(rate_sum * (HUNDRED - global_discount_pct) / HUNDRED)
            if vat_rounding == "line":
                vat = sum((round_cents(a * rate / HUNDRED) for a in rate_amounts), Decimal(0))
            else:
                vat = round_cents(base * rate / HUNDRED)
        s_rate = SURCHARGE_BY_VAT.get(rate, Decimal("0")) if surcharge else None
        s_amount = round_cents(base * s_rate / HUNDRED) if s_rate is not None else None
        rows.append(TaxRow(rate, base, vat, s_rate, s_amount, base + vat + (s_amount or Decimal(0))))

    subtotal = sum(amounts, Decimal(0))
    bases = sum((r.base for r in rows), Decimal(0))
    discount = subtotal - bases if global_discount_pct is not None else Decimal(0)
    withholding = round_cents(bases * withholding_rate / HUNDRED) if withholding_rate is not None else None
    supplied = sum(supplied_expenses, Decimal(0)) if supplied_expenses else None
    other = sum(other_charges, Decimal(0)) if other_charges else None
    total = sum((r.gross for r in rows), Decimal(0)) - (withholding or Decimal(0)) + (supplied or Decimal(0))
    total += other or Decimal(0)
    return Totals(amounts, subtotal, discount, tuple(rows), bases, withholding, supplied, other, total)


def verify_label_arithmetic(label: dict, *, prices_include_vat: bool, global_discount_pct: str | None) -> list[str]:
    """Inconsistencies between a schema-v2 label's printed figures; empty when they add up. Per-line VAT rounding is
    accepted as up to one cent of drift per line of the rate."""
    errors = []
    d = Decimal
    for i, line in enumerate(label["lines"]):
        expected = line_amount(
            LineInput(
                line["description"],
                d(line["quantity"]),
                d(line["unit_price"]),
                d(line["discount_pct"]) if line["discount_pct"] is not None else None,
                d(line["vat_rate"]),
            )
        )
        if expected != d(line["amount"]):
            errors.append(f"line {i}: amount {line['amount']} != {expected}")

    gross_total = Decimal(0)
    for row in label["tax_breakdown"]:
        rate = d(row["vat_rate"])
        rate_lines = [ln for ln in label["lines"] if d(ln["vat_rate"]) == rate]
        rate_sum = sum((d(ln["amount"]) for ln in rate_lines), Decimal(0))
        base, vat = d(row["base"]), d(row["vat_amount"])
        if prices_include_vat:
            if base + vat != rate_sum:
                errors.append(f"rate {rate}: base + vat {base + vat} != gross {rate_sum}")
        else:
            expected_base = rate_sum
            if global_discount_pct is not None:
                expected_base = round_cents(rate_sum * (HUNDRED - d(global_discount_pct)) / HUNDRED)
            if base != expected_base:
                errors.append(f"rate {rate}: base {base} != {expected_base}")
            drift = abs(vat - round_cents(base * rate / HUNDRED))
            if drift > CENT * max(len(rate_lines), 1) or (global_discount_pct is not None and drift):
                errors.append(f"rate {rate}: vat {vat} drifts {drift} from base x rate")
        surcharge = Decimal(0)
        if row["surcharge_rate"] is not None:
            surcharge = d(row["surcharge_amount"])
            if surcharge != round_cents(base * d(row["surcharge_rate"]) / HUNDRED):
                errors.append(f"rate {rate}: surcharge {surcharge} != base x {row['surcharge_rate']}%")
        gross_total += base + vat + surcharge

    if {d(ln["vat_rate"]) for ln in label["lines"]} != {d(r["vat_rate"]) for r in label["tax_breakdown"]}:
        errors.append("tax breakdown rates differ from line rates")
    wh = label["withholding"]
    withheld = Decimal(0)
    if wh["rate"] is not None:
        bases = sum((d(r["base"]) for r in label["tax_breakdown"]), Decimal(0))
        withheld = d(wh["amount"])
        if withheld != round_cents(bases * d(wh["rate"]) / HUNDRED):
            errors.append(f"withholding {withheld} != bases x {wh['rate']}%")
    supplied = d(label["supplied_expenses"]) if label["supplied_expenses"] is not None else Decimal(0)
    other = d(label["other_charges"]) if label["other_charges"] is not None else Decimal(0)
    expected_total = gross_total - withheld + supplied + other
    if d(label["total"]) != expected_total:
        errors.append(f"total {label['total']} != {expected_total}")
    return errors
