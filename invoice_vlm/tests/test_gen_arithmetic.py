"""Rounding and VAT breakdown of the synthetic invoices (host test: uv run ... pytest invoice_vlm/tests)."""

from decimal import Decimal as D

from invoice_vlm.gen.arithmetic import LineInput, compute_totals, line_amount, round_cents, verify_label_arithmetic


def _line(qty, price, vat, discount=None):
    return LineInput("x", D(qty), D(price), D(discount) if discount else None, D(vat))


def _totals(lines, **overrides):
    kwargs = {
        "prices_include_vat": False,
        "vat_rounding": "total",
        "global_discount_pct": None,
        "surcharge": False,
        "withholding_rate": None,
        "supplied_expenses": [],
    }
    return compute_totals(lines, **{**kwargs, **overrides})


def test_round_half_up_not_bankers():
    assert round_cents(D("0.125")) == D("0.13")
    assert round_cents(D("2.675")) == D("2.68")
    assert round_cents(D("-0.125")) == D("-0.13")
    assert line_amount(_line("1", "0.125", "21")) == D("0.13")


def test_line_discount_rounds_once():
    assert line_amount(_line("3", "19.99", "21", "12.5")) == D("52.47")  # 59.97 * 0.875 = 52.47375


def test_per_line_vat_rounding_differs_by_a_cent_from_total_rounding():
    lines = [_line("1", "0.05", "10")] * 3
    assert _totals(lines, vat_rounding="total").tax_rows[0].vat_amount == D("0.02")
    assert _totals(lines, vat_rounding="line").tax_rows[0].vat_amount == D("0.03")


def test_mixed_rates_breakdown_with_surcharge():
    t = _totals([_line("2", "50.00", "21"), _line("10", "3.15", "10"), _line("4", "2.50", "4")], surcharge=True)
    rows = {r.vat_rate: r for r in t.tax_rows}
    assert [r.vat_rate for r in t.tax_rows] == [D("21"), D("10"), D("4")]
    assert (rows[D("21")].base, rows[D("21")].vat_amount, rows[D("21")].surcharge_amount) == (
        D("100.00"),
        D("21.00"),
        D("5.20"),
    )
    assert (rows[D("10")].base, rows[D("10")].vat_amount, rows[D("10")].surcharge_amount) == (
        D("31.50"),
        D("3.15"),
        D("0.44"),
    )
    assert (rows[D("4")].base, rows[D("4")].vat_amount, rows[D("4")].surcharge_amount) == (
        D("10.00"),
        D("0.40"),
        D("0.05"),
    )
    assert t.total == D("171.74")


def test_vat_inclusive_ticket_splits_gross():
    t = _totals([_line("1", "10.00", "21"), _line("2", "1.10", "10")], prices_include_vat=True)
    rows = {r.vat_rate: r for r in t.tax_rows}
    assert (rows[D("21")].base, rows[D("21")].vat_amount) == (D("8.26"), D("1.74"))
    assert (rows[D("10")].base, rows[D("10")].vat_amount) == (D("2.00"), D("0.20"))
    assert t.total == D("12.20")


def test_withholding_supplied_and_global_discount():
    t = _totals(
        [_line("1", "1000.00", "21"), _line("1", "33.33", "21")],
        global_discount_pct=D("5"),
        withholding_rate=D("15"),
        supplied_expenses=[D("50.00")],
    )
    base = round_cents(D("1033.33") * D("0.95"))
    assert t.tax_rows[0].base == base == D("981.66")
    assert t.global_discount_amount == D("51.67")
    assert t.withholding_amount == D("147.25")
    assert t.total == base + D("206.15") - D("147.25") + D("50.00")


def _label(total="1110.00", vat="210.00", other=None):
    return {
        "lines": [
            {
                "description": "x",
                "quantity": "1",
                "unit_price": "1000.00",
                "discount_pct": None,
                "vat_rate": "21",
                "amount": "1000.00",
            }
        ],
        "tax_breakdown": [
            {"vat_rate": "21", "base": "1000.00", "vat_amount": vat, "surcharge_rate": None, "surcharge_amount": None}
        ],
        "withholding": {"rate": "15", "amount": "150.00"},
        "supplied_expenses": "50.00",
        "other_charges": other,
        "total": total,
    }


def test_other_charges_add_to_the_total():
    assert (
        verify_label_arithmetic(
            _label(total="1122.50", other="12.50"), prices_include_vat=False, global_discount_pct=None
        )
        == []
    )
    assert verify_label_arithmetic(
        _label(total="1110.00", other="12.50"), prices_include_vat=False, global_discount_pct=None
    )


def test_verify_accepts_consistent_label_and_refuses_a_cent_off():
    assert verify_label_arithmetic(_label(), prices_include_vat=False, global_discount_pct=None) == []
    assert verify_label_arithmetic(_label(total="1110.01"), prices_include_vat=False, global_discount_pct=None)
    assert verify_label_arithmetic(
        _label(vat="210.02", total="1110.02"), prices_include_vat=False, global_discount_pct=None
    )
