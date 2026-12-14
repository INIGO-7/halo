"""English date and number formats of the foreign-currency invoices, and their search as visibility needles."""

import datetime as dt
from decimal import Decimal

import pytest

from invoice_vlm.gen.formats import (
    ALT_DATE_FORMATS,
    DATE_FORMATS,
    NUMBER_STYLES,
    format_date,
    format_tax_id,
    number_style,
)
from invoice_vlm.gen.layout import discover_families
from invoice_vlm.gen.visibility import _find_all

DAY = dt.date(2025, 3, 5)


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("en_long", "March 5, 2025"),
        ("en_d_mon", "5 Mar 2025"),
        ("en_mdy_slash", "03/05/2025"),
        ("en_dmy_slash", "05/03/2025"),
    ],
)
def test_english_dates_print_as_expected(style, expected):
    assert format_date(DAY, style) == expected


def test_every_date_format_has_a_distinct_alternative():
    for style in DATE_FORMATS:
        alt = ALT_DATE_FORMATS[style]
        assert alt in DATE_FORMATS
        assert format_date(DAY, alt) != format_date(DAY, style)


@pytest.mark.parametrize(
    ("style", "value", "expected"),
    [
        ("en_grouped", "1234567.89", "1,234,567.89"),
        ("en_grouped", "-1234.50", "-1,234.50"),
        ("en_grouped", "999.99", "999.99"),
        ("en_plain", "1234567.89", "1234567.89"),
    ],
)
def test_english_numbers_group_thousands_with_commas(style, value, expected):
    assert NUMBER_STYLES[style].money(Decimal(value)) == expected


def test_english_number_needle_matches_only_whole_numbers():
    text = "Subtotal $1,234.56 VAT 0% Total 234.56 USD"
    hits = _find_all(text, NUMBER_STYLES["en_grouped"].number(Decimal("234.56")), "number")
    assert [text[a:b] for a, b in hits] == ["234.56"]
    assert hits[0][0] == text.index("Total 234.56") + len("Total ")


def test_family_formats_exist():
    for family in discover_families():
        assert set(family.params["date_format"]) <= set(DATE_FORMATS), family.name
        assert set(family.params["number_style"]) <= set(NUMBER_STYLES), family.name


def test_abono_puts_the_minus_after_the_number_and_zero_carries_no_sign():
    abono = number_style({"number_style": "es_grouped_eur", "abono_title": True}, "rectificativa")
    assert abono.money(Decimal("-1234.50")) == "1.234,50- €"
    assert abono.number(Decimal("-0.00")) == "0,00"
    plain = number_style({"number_style": "es_grouped_eur", "abono_title": True}, "factura")
    assert plain.money(Decimal("-1234.50")) == "-1.234,50 €"


@pytest.mark.parametrize(
    ("value", "printed"),
    [("B12345678", "B-12.345.678"), ("12345678Z", "12.345.678-Z"), ("X1234567L", "X-1234567-L")],
)
def test_dotted_tax_ids_group_the_digits(value, printed):
    assert format_tax_id(value, "dotted") == printed
