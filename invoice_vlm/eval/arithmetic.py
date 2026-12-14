"""Label-free check that an extracted invoice adds up: lines -> bases -> taxes -> total."""

from collections import defaultdict
from decimal import Decimal

from invoice_vlm.eval.normalization import AMOUNT_TOLERANCE, parse_amount

_HUNDRED = Decimal(100)
_ONE = Decimal(1)


def _required(value) -> Decimal:
    number = parse_amount(value)
    if number is None:
        raise ValueError(value)
    return number


def _optional(value) -> Decimal:
    return parse_amount(value) or Decimal(0)


def _close(a: Decimal, b: Decimal, terms: int = 1) -> bool:
    """Equal within one rounding step per summed printed term."""
    return abs(a - b) <= AMOUNT_TOLERANCE * max(terms, 1)


def _lines_add_up(sums: dict[Decimal, Decimal], counts: dict[Decimal, int], targets: dict[Decimal, Decimal]) -> bool:
    """Every rate's line sum times one document-wide factor `f` in (0, 1] equals its target.

    `f` is total target / total lines: 1 without a discount, `1 - d` under a document-level discount `d`,
    which schema v1 has no field for.
    """
    lines_total, target_total = sum(sums.values()), sum(targets.values())
    if lines_total == 0:
        return all(_close(t, Decimal(0), counts[r]) for r, t in targets.items())
    factor = target_total / lines_total
    if not Decimal(0) < factor <= _ONE + AMOUNT_TOLERANCE * len(sums) / abs(lines_total):
        return False
    return all(_close(sums[r] * factor, targets[r], counts[r] + 1) for r in targets)


def is_arith_consistent(doc, other_charges_in_total: bool) -> bool:
    """True when a parsed prediction's own figures agree with each other; False when any is missing.

    Checks, each within AMOUNT_TOLERANCE per printed term:
    - every tax row's `vat_amount = base * vat_rate` and `surcharge_amount = base * surcharge_rate`, with one
      step per line of that rate (VAT rounded line by line);
    - lines -> bases, skipped when there are no lines: the same rates, and per rate the line sum equals the
      base (net prices) or base + taxes (VAT-included prices), possibly after one document-level discount
      (`_lines_add_up`), one reading for the whole document;
    - `total = sum(base + vat + surcharge) - withholding.amount + supplied_expenses` (`+ other_charges` when
      `other_charges_in_total`, schema v2), with the line amounts in place of the tax rows when a document
      has none.
    """
    if not isinstance(doc, dict):
        return False
    try:
        sums: dict[Decimal, Decimal] = defaultdict(Decimal)
        counts: dict[Decimal, int] = defaultdict(int)
        lines = doc.get("lines") or []
        for line in lines:
            rate = _required(line["vat_rate"])
            sums[rate] += _required(line["amount"])
            counts[rate] += 1
        net, gross = {}, {}
        for row in doc["tax_breakdown"]:
            rate, base, vat = _required(row["vat_rate"]), _required(row["base"]), _required(row["vat_amount"])
            sur_rate, sur = _optional(row.get("surcharge_rate")), _optional(row.get("surcharge_amount"))
            steps = counts.get(rate, 1)
            if not (_close(base * rate / _HUNDRED, vat, steps) and _close(base * sur_rate / _HUNDRED, sur, steps)):
                return False
            net[rate], gross[rate] = base, base + vat + sur
        if not net and not lines:
            return False
        if net and lines:
            if set(sums) != set(net):
                return False
            if not (_lines_add_up(sums, counts, net) or _lines_add_up(sums, counts, gross)):
                return False
        subtotal = sum(gross.values()) if net else sum(sums.values())
        withholding = doc.get("withholding") or {}
        expected = subtotal - _optional(withholding.get("amount")) + _optional(doc.get("supplied_expenses"))
        if other_charges_in_total:
            expected += _optional(doc.get("other_charges"))
        return _close(_required(doc["total"]), expected, len(net or lines) + 1)
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return False
