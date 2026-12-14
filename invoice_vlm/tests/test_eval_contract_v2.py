"""Hand-written cases that pin the eval_version 2 contract (schema v2): each fails when its rule changes.

uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-eval.txt pytest invoice_vlm/tests
"""

import copy
import json

import pytest

from invoice_vlm.eval.aggregation import aggregate, paired_difference
from invoice_vlm.eval.arithmetic import is_arith_consistent
from invoice_vlm.eval.contracts import CONTRACTS, resolve_contract
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.eval.scoring import score_document

V1, V2 = CONTRACTS["1"], CONTRACTS["2"]

# 100.00 at 21 % -> 21.00; withholding 15 % = 15.00; supplied 5.00; a 2.50 deposit outside the VAT base:
# total = 100.00 + 21.00 - 15.00 + 5.00 + 2.50 = 113.50.
INVOICE = {
    "schema_version": "2",
    "document_type": "factura",
    "invoice_number": "F-2026/0042",
    "issue_date": "2026-03-14",
    "supplier": {"name": "Talleres Pérez, S.L.", "tax_id": "B12345674"},
    "customer": {"name": "Ana López García", "tax_id": "12345678Z"},
    "currency": "EUR",
    "lines": [
        {
            "description": "Reparación",
            "quantity": "1",
            "unit_price": "100.00",
            "discount_pct": None,
            "vat_rate": "21",
            "amount": "100.00",
        }
    ],
    "tax_breakdown": [
        {"vat_rate": "21", "base": "100.00", "vat_amount": "21.00", "surcharge_rate": None, "surcharge_amount": None}
    ],
    "withholding": {"rate": "15", "amount": "15.00"},
    "supplied_expenses": "5.00",
    "other_charges": "2.50",
    "total": "113.50",
    "regime_notes": None,
}
NO_INVOICE = {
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


def _label(doc_id="d1", gold=INVOICE, channel="digital"):
    return {"id": doc_id, "image": f"{doc_id}.png", "label": gold, "channel": channel}


def _score(gold, pred, doc_id="d1"):
    raw = json.dumps(pred, ensure_ascii=False)
    return score_document(_label(doc_id, gold), {"id": doc_id, "raw": raw}, V2)


def _with(doc, **changes):
    out = copy.deepcopy(doc)
    out.update(changes)
    return out


# --- contract selection and schema ------------------------------------------------------------------


def test_contract_follows_the_labels_schema_version():
    assert resolve_contract([_label()]) is V2
    # Both contracts are frozen: a change to either is a new eval_version.
    assert (V1.status, V2.status) == ("frozen", "frozen")
    v1_label = _label(gold={**INVOICE, "schema_version": "1"})
    assert resolve_contract([v1_label]) is V1
    with pytest.raises(ValueError, match="mix schema versions"):
        resolve_contract([_label(), {**v1_label, "id": "d2"}])
    with pytest.raises(ValueError, match="no eval contract"):
        resolve_contract([_label(gold={**INVOICE, "schema_version": "9"})])


def test_validity_is_checked_against_the_contracts_schema():
    raw = json.dumps(INVOICE)
    assert extract_json(raw, V2.schema_path).schema_valid
    assert not extract_json(raw, V1.schema_path).schema_valid
    assert extract_json(json.dumps(NO_INVOICE), V2.schema_path).schema_valid
    # A no_factura that still carries a figure breaks schema v2's conditional.
    assert not extract_json(json.dumps(_with(NO_INVOICE, total="10.00")), V2.schema_path).schema_valid


# --- nullable fields, currency, other_charges --------------------------------------------------------


def test_nullable_fields_credit_null_and_punish_invented_values():
    gold = _with(INVOICE, invoice_number=None, issue_date=None, supplier={"name": "Bar Pepe", "tax_id": None})
    right = _score(gold, gold)
    assert right.fields["invoice_number"] and right.fields["issue_date"] and right.fields["supplier.tax_id"]
    invented = _score(gold, _with(gold, invoice_number="F-1", issue_date="2026-03-14"))
    assert not invented.fields["invoice_number"] and not invented.fields["issue_date"]
    assert not invented.doc_exact
    dropped = _score(INVOICE, _with(INVOICE, issue_date=None))
    assert not dropped.fields["issue_date"] and not dropped.doc_exact


def test_currency_is_an_iso_code_and_critical():
    assert _score(INVOICE, _with(INVOICE, currency="eur ")).fields["currency"]
    symbol = _score(INVOICE, _with(INVOICE, currency="€"))
    assert not symbol.fields["currency"]
    assert not symbol.doc_exact
    assert "currency" in V2.critical_fields and "currency" not in V1.critical_fields


def test_other_charges_null_and_zero_agree_and_enter_the_total():
    no_charge = _with(INVOICE, other_charges=None, total="111.00")
    assert _score(no_charge, _with(no_charge, other_charges="0.00")).fields["other_charges"]
    assert not _score(INVOICE, _with(INVOICE, other_charges=None)).fields["other_charges"]
    assert is_arith_consistent(INVOICE, other_charges_in_total=True)
    assert not is_arith_consistent(INVOICE, other_charges_in_total=False)
    assert _score(INVOICE, INVOICE).arith_consistent and _score(INVOICE, INVOICE).label_arith_consistent


# --- no_factura ---------------------------------------------------------------------------------------


def test_no_factura_is_doc_exact_on_its_type_alone():
    routed = _score(NO_INVOICE, _with(NO_INVOICE, invoice_number="ALB-7"))
    assert routed.doc_exact and not routed.fields["invoice_number"]
    assert _score(NO_INVOICE, NO_INVOICE).arith_consistent
    assert not _score(NO_INVOICE, _with(NO_INVOICE, total="10.00")).arith_consistent
    kept = _score(NO_INVOICE, INVOICE)
    assert not kept.doc_exact
    lost = _score(INVOICE, NO_INVOICE)
    assert not lost.doc_exact and lost.pred_document_type == "no_factura"


def test_routing_precision_recall_and_lost_invoices():
    # gold: no, no, invoice, invoice, invoice; predicted: no, invoice, no, invoice, unreadable.
    plan = [(NO_INVOICE, NO_INVOICE), (NO_INVOICE, INVOICE), (INVOICE, NO_INVOICE), (INVOICE, INVOICE)]
    scores = [_score(gold, pred, f"d{i}") for i, (gold, pred) in enumerate(plan)]
    scores.append(score_document(_label("d4"), {"id": "d4", "raw": "ilegible"}, V2))
    metrics = aggregate(scores, None, eur_per_usd=1.0)
    routing = metrics["routing"]
    assert routing["no_factura_precision"] == pytest.approx(0.5)
    assert routing["no_factura_recall"] == pytest.approx(0.5)
    assert (routing["n_false_no_factura"], routing["false_no_factura_rate"]) == (1, pytest.approx(1 / 3))
    assert set(metrics["breakdowns"]["document_type"]) == {"factura", "no_factura"}
    assert "currency" not in metrics["breakdowns"]


def test_currency_breakdown_appears_with_a_foreign_currency():
    dollars = _with(INVOICE, currency="USD")
    scores = [_score(INVOICE, INVOICE, "d0"), _score(dollars, dollars, "d1"), _score(NO_INVOICE, NO_INVOICE, "d2")]
    assert set(aggregate(scores, None, eur_per_usd=1.0)["breakdowns"]["currency"]) == {"EUR", "USD", "null"}


def test_v1_scores_carry_no_routing_and_runs_of_two_contracts_do_not_pair():
    v1_gold = {k: v for k, v in INVOICE.items() if k != "other_charges"} | {"schema_version": "1"}
    v1_score = score_document(_label(gold=v1_gold), {"id": "d1", "raw": json.dumps(v1_gold)}, V1)
    metrics = aggregate([v1_score], None, eur_per_usd=1.0)
    assert "routing" not in metrics and "document_type" not in metrics["breakdowns"]
    with pytest.raises(ValueError, match="mix eval versions"):
        aggregate([v1_score, _score(INVOICE, INVOICE, "d2")], None, eur_per_usd=1.0)
    with pytest.raises(ValueError, match="one eval contract"):
        paired_difference([v1_score], [_score(INVOICE, INVOICE)])


def test_illegible_documents_leave_every_metric_and_are_reported_apart():
    illegible = _label("d2", _with(INVOICE, total="999.00"))
    illegible["metadata"] = {"channel": "photo", "illegible": True}
    scores = [_score(INVOICE, INVOICE, "d1"), score_document(illegible, {"id": "d2", "raw": "ilegible"}, V2)]
    metrics = aggregate(scores, None, eur_per_usd=1.0)
    assert metrics["n_docs"] == 1 and metrics["overall"]["doc_exact"] == 1.0
    assert set(metrics["breakdowns"]["channel"]) == {"digital"}
    assert metrics["illegible"] == {"n": 1, "doc_exact": 0.0}
    other = [scores[0], score_document(illegible, {"id": "d2", "raw": json.dumps(INVOICE)}, V2)]
    paired = paired_difference(scores, other)
    assert paired["n_docs"] == 1
    assert "illegible" not in aggregate(scores[:1], None, eur_per_usd=1.0)
