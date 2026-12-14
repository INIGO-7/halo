"""Schema-v2 label conventions the semantic layer owns: lines printed without quantity or price, no_factura,
foreign invoices without VAT and large totals."""

import random

import pytest
from faker import Faker

from invoice_vlm.gen import distributions
from invoice_vlm.gen.arithmetic import verify_label_arithmetic
from invoice_vlm.gen.distributions import Profile
from invoice_vlm.gen.semantic import sample_document


def _docs(probabilities: dict, n: int = 80):
    distributions.use_profile(Profile(probabilities=probabilities))
    fake = Faker("es_ES")
    try:
        for seed in range(n):
            fake.seed_instance(seed)
            yield sample_document(random.Random(seed), fake)
    finally:
        distributions.use_profile(Profile())


def test_amount_only_lines_label_quantity_one_and_price_equal_to_amount():
    seen = 0
    for doc in _docs({"amount_only_lines": 1.0, "no_factura": 0.0}):
        if "lines.quantity" not in doc.unprinted:
            continue
        seen += 1
        label = doc.label()
        for line in label["lines"]:
            assert line["quantity"] == "1" and line["unit_price"] == line["amount"] and line["discount_pct"] is None
        if "lines.vat_rate" in doc.unprinted:
            assert len({line["vat_rate"] for line in label["lines"]}) == 1
    assert seen > 20


def test_foreign_invoices_without_vat_label_rate_zero_and_only_a_printed_regime():
    seen_hidden = seen_unlabelled = 0
    for doc in _docs({"foreign_currency": 1.0, "no_factura": 0.0, "foreign_vat_hidden": 0.5}, 120):
        if doc.currency == "EUR":
            continue
        label = doc.label()
        if doc.legends:
            assert label["regime_notes"] in ("no_sujeto", "inversion_sujeto_pasivo")
        else:
            assert label["regime_notes"] is None
            seen_unlabelled += 1
        assert {line["vat_rate"] for line in label["lines"]} == {"0"}
        assert [row["vat_rate"] for row in label["tax_breakdown"]] == ["0"]
        assert label["tax_breakdown"][0]["vat_amount"] == "0.00"
        seen_hidden += "tax_breakdown" in doc.unprinted
    assert seen_hidden > 10 and seen_unlabelled > 5


def test_large_amounts_reach_four_digits_and_keep_the_arithmetic():
    totals = []
    for doc in _docs({"large_amounts": 1.0, "no_factura": 0.0}, 120):
        if doc.kind == "ticket":
            continue
        label = doc.label()
        assert not verify_label_arithmetic(
            label,
            prices_include_vat=doc.prices_include_vat,
            global_discount_pct=str(doc.global_discount_pct) if doc.global_discount_pct is not None else None,
        )
        if "lines.quantity" in doc.unprinted:
            assert all(line["quantity"] == "1" for line in label["lines"])
        if doc.document_type == "rectificativa":  # a partial correction refunds a fraction of the scaled invoice
            continue
        totals.append(abs(float(label["total"])))
    assert totals and min(totals) >= 900


@pytest.mark.parametrize("seed_count", [40])
def test_no_factura_label_is_all_null(seed_count):
    docs = list(_docs({"no_factura": 1.0}, seed_count))
    assert docs and all(d.kind == "no_factura" for d in docs)
    for doc in docs:
        label = doc.label()
        assert label["lines"] == [] and label["tax_breakdown"] == []
        assert label["total"] is None and label["currency"] is None and label["supplier"]["name"] is None


def test_full_invoices_follow_the_real_line_counts():
    counts = [
        len(doc.lines)
        for doc in _docs({"no_factura": 0.0, "rectificativa": 0.0, "multipage": 0.0, "foreign_currency": 0.0}, 400)
        if not doc.is_ticket and doc.sector != "suministros"
    ]
    one, two_three = (sum(n == 1 for n in counts), sum(n in (2, 3) for n in counts))
    assert one / len(counts) > 0.45 and 0.1 < two_three / len(counts) < 0.35
    assert sum(n >= 9 for n in counts) / len(counts) > 0.05  # the long tail stays


def test_exports_are_exempt_with_zero_vat_and_a_foreign_customer():
    seen = 0
    for doc in _docs({"export": 1.0, "no_factura": 0.0}):
        if doc.regime != "export":
            continue
        seen += 1
        label = doc.label()
        assert label["regime_notes"] == "exento"
        assert all(line["vat_rate"] == "0" for line in label["lines"])
        assert doc.customer.address_lines[-1] in {"United States", "Ireland", "United Kingdom", "Switzerland"}
        assert not verify_label_arithmetic(
            label,
            prices_include_vat=doc.prices_include_vat,
            global_discount_pct=str(doc.global_discount_pct) if doc.global_discount_pct is not None else None,
        )
    assert seen > 40


def test_full_invoices_mix_vat_rates_like_the_real_ones():
    full = [doc for doc in _docs({}, n=2000) if doc.document_type in ("factura", "rectificativa")]
    multi = sum(len(doc.totals.tax_rows) > 1 for doc in full) / len(full)
    assert 0.15 <= multi <= 0.22
