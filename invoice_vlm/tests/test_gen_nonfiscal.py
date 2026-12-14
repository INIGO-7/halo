"""no_factura content: every subtype is reproducible from its seeds and keeps the invariants a reader of the printed
document would check (a delivery note shows no money, a statement's balances chain, a payslip nets out), and every
subtype has a template family to print it."""

import random
from decimal import Decimal

import pytest
import yaml
from faker import Faker

from invoice_vlm.gen.arithmetic import round_cents
from invoice_vlm.gen.layout import TEMPLATES_DIR
from invoice_vlm.gen.nonfiscal import MAX_LISTED_LINES, MAX_MOVEMENTS, NONFISCAL_WEIGHTS, build_nonfiscal
from invoice_vlm.gen.semantic import sample_document

SEEDS = range(40)
ALBARAN_LINE_KEYS = {"code", "description", "quantity", "unit", "lot"}
MONEY_WORDS = ("price", "amount", "total", "importe", "precio", "balance", "vat", "base")


def _draw(seed: int, subtype: str) -> tuple[dict, object]:
    fake = Faker("es_ES")
    fake.seed_instance(seed)
    doc = sample_document(random.Random(seed), fake)
    fake.seed_instance(seed + 1)
    return build_nonfiscal(random.Random(seed + 1), fake, subtype, doc), doc


def _keys(value) -> set[str]:
    """Every dict key anywhere inside ``value``."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list | tuple):
        return {k for v in value for k in _keys(v)}
    return set()


@pytest.mark.parametrize("subtype", sorted(NONFISCAL_WEIGHTS))
def test_same_seeds_same_content(subtype):
    first, _ = _draw(3, subtype)
    again, _ = _draw(3, subtype)
    other, _ = _draw(4, subtype)
    assert first == again
    assert first["type"] == subtype
    assert first != other


def test_unknown_subtype_raises():
    with pytest.raises(KeyError, match="factura_falsa"):
        _draw(0, "factura_falsa")


def test_every_subtype_has_a_family_and_families_name_known_subtypes():
    covered = set()
    for spec_path in TEMPLATES_DIR.glob("*/family.yaml"):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        if spec["kind"] != "no_factura":
            continue
        types = set(spec["nonfiscal_types"])
        assert types and types <= set(NONFISCAL_WEIGHTS), spec_path
        covered |= types
    assert covered == set(NONFISCAL_WEIGHTS)


@pytest.mark.parametrize("seed", SEEDS)
def test_albaran_carries_no_money(seed):
    content, _ = _draw(seed, "albaran")
    assert 1 <= len(content["lines"]) <= MAX_LISTED_LINES
    for line in content["lines"]:
        assert set(line) == ALBARAN_LINE_KEYS
        assert line["quantity"] > 0
    assert not [k for k in _keys(content) if any(w in k.lower() for w in MONEY_WORDS)]


@pytest.mark.parametrize("seed", SEEDS)
def test_extracto_balances_chain(seed):
    content, _ = _draw(seed, "extracto")
    movements = content["movements"]
    assert 8 <= len(movements) <= MAX_MOVEMENTS
    balance = content["opening_balance"]
    for m in movements:
        balance += m["amount"]
        assert m["balance"] == balance
        assert m["amount"] == m["amount"].quantize(Decimal("0.01")) and m["amount"] != 0
    assert [m["date"] for m in movements] == sorted(m["date"] for m in movements)
    assert content["closing_balance"] == balance
    assert content["opening_balance"] + content["total_in"] - content["total_out"] == balance


@pytest.mark.parametrize("seed", SEEDS)
def test_nomina_nets_out(seed):
    content, _ = _draw(seed, "nomina")
    earnings = sum(e["amount"] for e in content["earnings"])
    deductions = sum(x["amount"] for x in content["deductions"])
    assert content["total_earnings"] == earnings
    assert content["total_deductions"] == deductions
    assert content["net_pay"] == earnings - deductions > 0
    for x in content["deductions"]:
        if x["rate"] is not None:
            assert x["amount"] == round_cents(x["base"] * x["rate"] / 100)
    irpf = next(x for x in content["deductions"] if "IRPF" in x["concept"])
    assert irpf["rate"] == content["irpf_rate"]
    assert content["period_start"] <= content["pay_date"] == content["period_end"]


@pytest.mark.parametrize("subtype", ["proforma", "presupuesto"])
@pytest.mark.parametrize("seed", SEEDS)
def test_priced_documents_add_up(seed, subtype):
    content, _ = _draw(seed, subtype)
    lines = content["lines"]
    assert 1 <= len(lines) <= MAX_LISTED_LINES
    for ln in lines:
        gross = ln["quantity"] * ln["unit_price"] * (100 - (ln["discount_pct"] or 0)) / 100
        assert ln["amount"] == round_cents(gross)
    assert content["subtotal"] == sum(ln["amount"] for ln in lines)
    assert sum(r["base"] for r in content["tax_rows"]) == content["subtotal"]
    assert content["total"] == content["subtotal"] + content["vat_total"]
    assert content["valid_until"] > content["date"]


@pytest.mark.parametrize("seed", SEEDS)
def test_voucher_and_fee_receipt_amounts(seed):
    voucher, doc = _draw(seed, "voucher_tpv")
    assert voucher["amount"] == abs(doc.totals.total)
    assert voucher["card_mask"].endswith(doc.extra["codes"]["card_last4"])
    receipt, _ = _draw(seed, "recibo_cuota")
    assert receipt["total"] == sum(i["amount"] for i in receipt["items"]) > 0
    assert receipt["period_start"] <= receipt["date"] <= receipt["period_end"]
