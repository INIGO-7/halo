"""Normalization and comparison of single invoice fields (amounts, tax ids, dates, names, numbers)."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from invoice_vlm.gen.tax_ids import EU_VAT_COUNTRIES, is_valid_eu_vat, is_valid_nif

AMOUNT_TOLERANCE = Decimal("0.01")
NAME_MIN_SIMILARITY = 0.9

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TAX_ID_SEPARATORS = re.compile(r"[\s\-./]")
# Spanish legal-form suffixes, matched on the upper-cased name before punctuation is removed.
_LEGAL_FORM = re.compile(
    r"(?<![A-Z0-9])(S\.?\s?L\.?\s?[UL]\.?|S\.?\s?A\.?\s?U\.?|S\.?\s?L\.?|S\.?\s?A\.?|S\.?\s?COOP\.?|C\.?\s?B\.?)(?![A-Z0-9])"
)
_NON_ALNUM = re.compile(r"[^A-Z0-9 ]+")
_SPACES = re.compile(r"\s+")


def parse_amount(value) -> Decimal | None:
    """Parse an amount or rate written as a number or as text; None when absent or unreadable.

    Normalization: currency signs, `%` and spaces are dropped. With both `.` and `,` present the later one
    is the decimal separator and the other a thousands separator; a lone `,` is decimal; a lone `.` is
    decimal (schema v1's format). A trailing minus (`12.00-`) is read as negative.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float | Decimal):
        return Decimal(str(value))
    if not isinstance(value, str):
        return None
    text = re.sub(r"[\s€%]|EUR", "", value.upper())
    if text.endswith("-"):
        text = "-" + text[:-1]
    if "," in text and "." in text:
        thousands = "." if text.rfind(",") > text.rfind(".") else ","
        text = text.replace(thousands, "").replace(",", ".")
    else:
        text = text.replace(",", ".")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def amounts_match(pred, gold) -> bool:
    """Equal within AMOUNT_TOLERANCE (inclusive); two absent values match, absent vs present does not."""
    p, g = parse_amount(pred), parse_amount(gold)
    if p is None or g is None:
        return p is None and g is None and _is_absent(pred) and _is_absent(gold)
    return abs(p - g) <= AMOUNT_TOLERANCE


def optional_amounts_match(pred, gold) -> bool:
    """`amounts_match` for a charge that may be absent: null and zero both mean no charge and match."""
    return amounts_match(Decimal(0) if _is_absent(pred) else pred, Decimal(0) if _is_absent(gold) else gold)


def _is_absent(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def normalize_tax_id(value) -> str | None:
    """Upper-case and drop spaces, dashes, dots and slashes."""
    if not isinstance(value, str) or not value.strip():
        return None
    return _TAX_ID_SEPARATORS.sub("", value).upper()


def _without_spanish_prefix(tax_id: str) -> str:
    """A Spanish NIF/NIE/CIF without its `ES` VAT prefix; any other ID unchanged."""
    return tax_id[2:] if tax_id.startswith("ES") and len(tax_id) == 11 else tax_id


def _spanish_or_eu_form(value) -> str | None:
    """The normalized ID if its form has a check digit this module knows (Spanish NIF/NIE/CIF, with or
    without the ES prefix, or DE/FR/IT/PT VAT), else None."""
    tax_id = normalize_tax_id(value)
    if tax_id is None:
        return None
    tax_id = _without_spanish_prefix(tax_id)
    if len(tax_id) == 9 and not tax_id[:2].isalpha():
        return tax_id
    return tax_id if tax_id[:2] in EU_VAT_COUNTRIES else None


def is_checkable_tax_id(value) -> bool:
    return _spanish_or_eu_form(value) is not None


def has_valid_check_digit(value) -> bool:
    """True when a checkable ID's check digit holds; needs no label, so it also reads unlabeled documents."""
    tax_id = _spanish_or_eu_form(value)
    if tax_id is None:
        return False
    return is_valid_eu_vat(tax_id) if tax_id[:2].isalpha() else is_valid_nif(tax_id)


def tax_ids_match(pred, gold) -> bool:
    """Equal after `normalize_tax_id`, a Spanish ID's `ES` prefix dropped on both sides."""
    pred, gold = normalize_tax_id(pred), normalize_tax_id(gold)
    if pred is None or gold is None:
        return pred is None and gold is None
    return _without_spanish_prefix(pred) == _without_spanish_prefix(gold)


def dates_match(pred, gold) -> bool:
    """Exact match of ISO `YYYY-MM-DD` strings; a non-ISO prediction is wrong. Absent matches only absent
    (schema v2 lets a label's date be null; a v1 label always has one)."""
    if _is_absent(pred) or _is_absent(gold):
        return _is_absent(pred) and _is_absent(gold)
    return isinstance(pred, str) and bool(_ISO_DATE.match(pred.strip())) and pred.strip() == gold


def currencies_match(pred, gold) -> bool:
    """ISO 4217 codes equal after trimming and upper-casing; absent matches only absent. A symbol is wrong."""
    if _is_absent(pred) or _is_absent(gold):
        return _is_absent(pred) and _is_absent(gold)
    return isinstance(pred, str) and pred.strip().upper() == gold


def normalize_invoice_number(value) -> str | None:
    """Upper-case and drop whitespace; dashes and slashes are part of the number and are kept."""
    if value is None or isinstance(value, bool | dict | list):
        return None
    text = _SPACES.sub("", str(value)).upper()
    return text or None


def invoice_numbers_match(pred, gold) -> bool:
    return normalize_invoice_number(pred) == normalize_invoice_number(gold)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_text(value) -> str:
    """Upper-case, strip accents, drop punctuation and collapse whitespace."""
    if not isinstance(value, str):
        return ""
    text = _NON_ALNUM.sub(" ", _strip_accents(value).upper())
    return _SPACES.sub(" ", text).strip()


def normalize_name(value) -> str:
    """`normalize_text` after removing legal forms (S.L., SL, S.L.U., S.A., S.A.U., S.COOP., C.B.)."""
    if not isinstance(value, str):
        return ""
    return normalize_text(_LEGAL_FORM.sub(" ", _strip_accents(value).upper()))


def similarity(a: str, b: str) -> float:
    """Ratcliff/Obershelp similarity in [0, 1]; two empty strings are identical."""
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def names_match(pred, gold) -> bool:
    """Absent matches absent; otherwise normalized names equal or at least NAME_MIN_SIMILARITY similar."""
    if _is_absent(pred) or _is_absent(gold):
        return _is_absent(pred) and _is_absent(gold)
    p, g = normalize_name(pred), normalize_name(gold)
    return p == g or similarity(p, g) >= NAME_MIN_SIMILARITY


def enums_match(pred, gold) -> bool:
    return pred == gold
