"""Hand-written cases that pin the eval_version 1 contract: each fails when its metric's rule changes.

uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-eval.txt pytest invoice_vlm/tests
"""

import copy
import json

import pytest

from invoice_vlm.eval.aggregation import CHANNEL_WEIGHTS, aggregate, paired_difference, resolve_channel_weights
from invoice_vlm.eval.arithmetic import is_arith_consistent
from invoice_vlm.eval.contracts import CONTRACTS
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.eval.lines import match_lines, prf
from invoice_vlm.eval.normalization import (
    amounts_match,
    dates_match,
    has_valid_check_digit,
    invoice_numbers_match,
    is_checkable_tax_id,
    names_match,
    normalize_name,
    optional_amounts_match,
    parse_amount,
    tax_ids_match,
)
from invoice_vlm.eval.score import score_split
from invoice_vlm.eval.scoring import score_document

V1 = CONTRACTS["1"]


def _extract(raw):
    return extract_json(raw, V1.schema_path)


def _score(label, prediction):
    return score_document(label, prediction, V1)


def _adds_up(doc):
    return is_arith_consistent(doc, other_charges_in_total=False)


# A consistent two-rate invoice with withholding and supplied expenses:
# 100.00 + 40.00 at 21 % -> 140.00 + 29.40; 10.00 at 10 % -> 1.00; withholding 15 % of 150.00 = 22.50;
# total = 150.00 + 30.40 - 22.50 + 5.00 = 162.90.
GOLD = {
    "schema_version": "1",
    "document_type": "factura",
    "invoice_number": "F-2026/0042",
    "issue_date": "2026-03-15",
    "supplier": {"name": "Talleres Pérez, S.L.", "tax_id": "B12345678"},
    "customer": {"name": "Ana López García", "tax_id": "12345678Z"},
    "currency": "EUR",
    "lines": [
        {
            "description": "Revisión anual caldera",
            "quantity": "1",
            "unit_price": "100.00",
            "discount_pct": None,
            "vat_rate": "21",
            "amount": "100.00",
        },
        {
            "description": "Sustitución termopar",
            "quantity": "2",
            "unit_price": "20.00",
            "discount_pct": None,
            "vat_rate": "21",
            "amount": "40.00",
        },
        {
            "description": "Desplazamiento",
            "quantity": "1",
            "unit_price": "10.00",
            "discount_pct": None,
            "vat_rate": "10",
            "amount": "10.00",
        },
    ],
    "tax_breakdown": [
        {"vat_rate": "21", "base": "140.00", "vat_amount": "29.40", "surcharge_rate": None, "surcharge_amount": None},
        {"vat_rate": "10", "base": "10.00", "vat_amount": "1.00", "surcharge_rate": None, "surcharge_amount": None},
    ],
    "withholding": {"rate": "15", "amount": "22.50"},
    "supplied_expenses": "5.00",
    "total": "162.90",
    "regime_notes": None,
}


def _label(doc_id="d1", channel="digital", gold=GOLD):
    return {
        "id": doc_id,
        "image": f"{doc_id}.png",
        "label": gold,
        "channel": channel,
        "template_family": "t1",
        "regime": "general",
    }


def _prediction(doc, doc_id="d1", wrap=None):
    raw = json.dumps(doc, ensure_ascii=False)
    return {"id": doc_id, "raw": wrap.format(raw) if wrap else raw}


# --- extraction rule -------------------------------------------------------------------------------------


def test_extraction_order_raw_fence_braces():
    plain = json.dumps(GOLD)
    assert _extract(plain).rule == "raw"
    assert _extract(f"Aquí tienes:\n```json\n{plain}\n```\nGracias").rule == "fence"
    assert _extract(f"```\n{plain}\n```").rule == "fence"
    assert _extract(f"El resultado es {plain} y nada más").rule == "braces"
    assert _extract(f"<think>dudo entre {{ y }}</think>\n{plain}").rule == "raw"


def test_extraction_takes_first_parsable_fence_and_never_repairs():
    first, second = {"total": "1"}, {"total": "2"}
    text = f"```json\nno es json\n```\n```json\n{json.dumps(first)}\n```\n```json\n{json.dumps(second)}\n```"
    assert _extract(text).obj == first
    assert _extract('{"total": "1",}').obj is None
    assert _extract("[1, 2]").obj is None
    assert _extract("").obj is None and _extract(None).rule is None


def test_schema_validity_is_separate_from_parsing():
    assert _extract(json.dumps(GOLD)).schema_valid
    numeric_total = {**GOLD, "total": 162.90}
    result = _extract(json.dumps(numeric_total))
    assert result.obj is not None and not result.schema_valid


# --- field normalization ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1234.56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1234,56", "1234.56"),
        ("1 234,56 €", "1234.56"),
        ("21%", "21"),
        ("12.00-", "-12.00"),
        (7, "7"),
        ("abc", None),
        (None, None),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == (None if expected is None else parse_amount(expected))


def test_amount_tolerance_is_one_cent_inclusive():
    assert amounts_match("100.01", "100.00")
    assert amounts_match("99,99", "100.00")
    assert not amounts_match("100.02", "100.00")
    assert amounts_match(None, None)
    assert not amounts_match("0.00", None)
    assert not amounts_match(None, "0.00")


def test_optional_charges_treat_null_as_zero():
    assert optional_amounts_match("0,00", None) and optional_amounts_match(None, "0")
    assert not optional_amounts_match("5.00", None)
    pred = copy.deepcopy(GOLD)
    pred["tax_breakdown"][0].update(surcharge_rate="0", surcharge_amount="0.00")
    assert _score(_label(), _prediction(pred)).fields["tax_breakdown"]


def test_tax_id_drops_spaces_and_dashes():
    assert tax_ids_match("b-1234 5678", "B12345678")
    assert not tax_ids_match("B12345679", "B12345678")
    assert tax_ids_match(None, None)
    assert tax_ids_match("ES B-12345678", "B12345678")
    assert tax_ids_match("B12345678", "esb12345678")
    assert not tax_ids_match("ES B12345679", "B12345678")
    assert not tax_ids_match("DE123456789", "123456789")
    assert not tax_ids_match("ESB12345678", None)


def test_dates_must_be_iso():
    assert dates_match("2026-03-15", "2026-03-15")
    assert not dates_match("15/03/2026", "2026-03-15")
    assert not dates_match("2026-03-16", "2026-03-15")


def test_invoice_number_keeps_dashes_drops_spaces():
    assert invoice_numbers_match("f-2026/ 0042", "F-2026/0042")
    assert not invoice_numbers_match("F20260042", "F-2026/0042")


def test_names_drop_legal_forms_and_tolerate_small_typos():
    assert normalize_name("Talleres Pérez, S.L.") == normalize_name("TALLERES PEREZ SL") == "TALLERES PEREZ"
    assert normalize_name("Distribuciones Norte S.A.U.") == "DISTRIBUCIONES NORTE"
    assert names_match("Talleres Peres SL", "Talleres Pérez, S.L.")
    assert not names_match("Talleres Gómez SL", "Talleres Pérez, S.L.")
    assert names_match(None, None) and not names_match("X", None)


# --- line matching ---------------------------------------------------------------------------------------


def _line(description, amount="1.00"):
    return {"description": description, "amount": amount}


def test_hungarian_beats_greedy():
    # Greedy would pair pred "CAFE CON LECHE" with gold "CAFE CON LECHE G" (best single score) and leave
    # "CAFE CON LECHE GRANDE" with a poor partner; the assignment matches both.
    pred = [_line("cafe con leche g"), _line("cafe con leche")]
    gold = [_line("cafe con leche"), _line("cafe con leche grande")]
    assert match_lines(pred, gold).matched == 2


def test_line_threshold_amount_and_counts():
    pred = [_line("Pan de molde", "2.10"), _line("Tornillos M8", "3.00"), _line("Leche entera", "0.95")]
    gold = [_line("PAN DE MOLDE", "2.10"), _line("Aceite de oliva", "6.50"), _line("Leche entera 1L", "0.99")]
    counts = match_lines(pred, gold)
    assert (counts.matched, counts.predicted, counts.gold, counts.amount_correct) == (2, 3, 3, 1)
    assert prf(2, 3, 3) == pytest.approx((2 / 3, 2 / 3, 2 / 3))


def test_repeated_descriptions_pair_by_amount():
    pred = [_line("Menu del dia", "12.00"), _line("Menu del dia", "15.00")]
    gold = [_line("Menu del dia", "15.00"), _line("Menu del dia", "12.00")]
    assert match_lines(pred, gold).amount_correct == 2


def test_empty_lines():
    assert prf(0, 0, 0) == (1.0, 1.0, 1.0)
    assert prf(0, 0, 2)[2] == 0.0
    assert match_lines(None, [_line("x")]).gold == 1


# --- doc_exact -------------------------------------------------------------------------------------------


def test_perfect_prediction_scores_everything():
    score = _score(_label(), _prediction(GOLD, wrap="```json\n{}\n```"))
    assert score.json_valid and score.doc_exact and score.doc_exact_valid and score.arith_consistent
    assert all(score.fields.values())
    assert (score.lines_matched, score.lines_amount_correct) == (3, 3)


@pytest.mark.parametrize(
    ("field", "edit"),
    [
        ("supplier.tax_id", lambda d: d["supplier"].update(tax_id="B12345670")),
        ("issue_date", lambda d: d.update(issue_date="2026-03-16")),
        ("invoice_number", lambda d: d.update(invoice_number="F-2026/0043")),
        ("total", lambda d: d.update(total="162.92")),
        ("tax_breakdown", lambda d: d["tax_breakdown"][1].update(vat_amount="1.10")),
        ("tax_breakdown", lambda d: d["tax_breakdown"].pop()),
    ],
)
def test_each_critical_field_breaks_doc_exact(field, edit):
    assert field in V1.critical_fields
    pred = copy.deepcopy(GOLD)
    edit(pred)
    score = _score(_label(), _prediction(pred))
    assert not score.fields[field] and not score.doc_exact


def test_non_critical_errors_and_formatting_keep_doc_exact():
    pred = copy.deepcopy(GOLD)
    pred["customer"]["name"] = "Otro Cliente"
    pred["supplier"]["tax_id"] = "B-12345678"
    pred["total"] = "162,90"
    pred["tax_breakdown"].reverse()
    score = _score(_label(), _prediction(pred))
    assert score.doc_exact and not score.fields["customer.name"]
    assert not score.json_valid and not score.doc_exact_valid


def test_missing_and_unparsable_predictions_score_zero():
    missing = _score(_label(), None)
    garbage = _score(_label(), {"id": "d1", "raw": "no puedo leer la imagen"})
    for score in (missing, garbage):
        assert not score.json_parsed and not score.doc_exact and not any(score.fields.values())
    assert missing.error == "missing prediction" and garbage.error is None


# --- arithmetic ------------------------------------------------------------------------------------------


def test_arith_consistent_chain():
    assert _adds_up(GOLD)
    assert not _adds_up({**GOLD, "total": "163.90"})
    assert not _adds_up({**GOLD, "supplied_expenses": None})
    broken_line = copy.deepcopy(GOLD)
    broken_line["lines"][0]["amount"] = "90.00"
    assert not _adds_up(broken_line)
    assert not _adds_up(None) and not _adds_up({"total": "1"})


def test_arith_accepts_vat_included_lines():
    ticket = {
        "lines": [
            {"description": "Cafe", "vat_rate": "10", "amount": "1.65"},
            {"description": "Tostada", "vat_rate": "10", "amount": "2.20"},
        ],
        "tax_breakdown": [
            {"vat_rate": "10", "base": "3.50", "vat_amount": "0.35", "surcharge_rate": None, "surcharge_amount": None}
        ],
        "withholding": {"rate": None, "amount": None},
        "supplied_expenses": None,
        "total": "3.85",
    }
    assert _adds_up(ticket)


def test_arith_accepts_one_document_discount_but_not_an_inflated_base():
    discounted = copy.deepcopy(GOLD)
    # A 10 % global discount: lines still 100 + 40 | 10, bases 126.00 | 9.00.
    discounted["tax_breakdown"] = [
        {"vat_rate": "21", "base": "126.00", "vat_amount": "26.46", "surcharge_rate": None, "surcharge_amount": None},
        {"vat_rate": "10", "base": "9.00", "vat_amount": "0.90", "surcharge_rate": None, "surcharge_amount": None},
    ]
    discounted["withholding"] = {"rate": "15", "amount": "20.25"}
    discounted["total"] = "147.11"
    assert _adds_up(discounted)
    uneven = copy.deepcopy(discounted)
    uneven["tax_breakdown"][1].update(base="10.00", vat_amount="1.00")
    uneven["total"] = "148.21"
    assert not _adds_up(uneven)
    inflated = copy.deepcopy(GOLD)
    inflated["tax_breakdown"][0].update(base="150.00", vat_amount="31.50")
    inflated["total"] = "175.00"
    assert not _adds_up(inflated)


def test_arith_allows_vat_rounded_per_line():
    # Three 0.02 lines at 21 %: each line's VAT rounds to 0.00, so the row prints 0.00 against 0.0126 exact,
    # beyond one step but within one step per line.
    doc = {
        "lines": [{"vat_rate": "21", "amount": "0.02"}] * 3,
        "tax_breakdown": [
            {"vat_rate": "21", "base": "0.06", "vat_amount": "0.00", "surcharge_rate": None, "surcharge_amount": None}
        ],
        "total": "0.06",
    }
    assert _adds_up(doc)
    assert not _adds_up({**doc, "tax_breakdown": [{**doc["tax_breakdown"][0], "vat_amount": "0.05"}]})


# --- aggregation -----------------------------------------------------------------------------------------


def test_channel_weights_and_unknown_channel():
    assert CHANNEL_WEIGHTS == {"digital": 0.7, "scan": 0.2, "photo": 0.1}
    assert resolve_channel_weights({"scan", "photo"}) == pytest.approx({"photo": 1 / 3, "scan": 2 / 3})
    with pytest.raises(ValueError, match="fax"):
        resolve_channel_weights({"digital", "fax"})


def test_headline_is_channel_weighted_with_deterministic_ci():
    wrong = {**GOLD, "total": "1.00"}
    # digital 2/2 exact, scan 1/2, photo 0/2 -> 0.7 * 1 + 0.2 * 0.5 + 0.1 * 0 = 0.8; unweighted 0.5.
    plan = [("digital", GOLD), ("digital", GOLD), ("scan", GOLD), ("scan", wrong), ("photo", wrong), ("photo", wrong)]
    scores = [_score(_label(f"d{i}", channel), _prediction(doc, f"d{i}")) for i, (channel, doc) in enumerate(plan)]
    first = aggregate(scores, None, eur_per_usd=1.0)
    head = first["headline"]["metrics"]["doc_exact"]
    assert head["value"] == pytest.approx(0.8)
    assert first["overall"]["doc_exact"] == pytest.approx(0.5)
    assert head["ci_low"] <= head["value"] <= head["ci_high"]
    assert aggregate(scores, None, eur_per_usd=1.0)["headline"] == first["headline"]
    assert first["breakdowns"]["channel"]["scan"]["doc_exact"] == pytest.approx(0.5)
    assert "template" not in first["breakdowns"]
    seen = aggregate(scores, {"t1"}, eur_per_usd=1.0)["breakdowns"]["template"]
    assert list(seen) == ["seen"]


def test_summary_renders_without_cost_or_latency(tmp_path):
    # Predictions written by hand (a label audit) carry no latency or cost; the summary says n/a.
    (tmp_path / "labels.jsonl").write_text(json.dumps(_label("d0")) + "\n")
    (tmp_path / "predictions.jsonl").write_text(json.dumps(_prediction(GOLD, "d0")) + "\n")
    metrics = score_split(tmp_path / "predictions.jsonl", tmp_path / "labels.jsonl", tmp_path / "eval")
    assert metrics["headline"]["metrics"]["doc_exact"]["value"] == 1.0
    text = (tmp_path / "eval" / "summary.md").read_text()
    assert "n/a s per document" in text
    assert "n/a EUR per 1,000" in text


def test_paired_difference_is_channel_weighted_and_paired():
    wrong = {**GOLD, "total": "1.00"}
    labels = [_label("d0", "digital"), _label("d1", "digital"), _label("d2", "scan"), _label("d3", "photo")]
    run_a = [_score(label, _prediction(wrong, label["id"])) for label in labels]
    # B fixes the scan document only: +0.2 on the channel-weighted doc_exact.
    run_b = [_score(label, _prediction(GOLD if label["id"] == "d2" else wrong, label["id"])) for label in labels]
    diff = paired_difference(run_a, run_b)
    exact = diff["metrics"]["doc_exact"]
    assert (exact["a"], exact["b"], exact["delta"]) == pytest.approx((0.0, 0.2, 0.2))
    assert diff["doc_exact_discordant"] == {"a_only": 0, "b_only": 1}
    assert diff["metrics"]["field.total"]["delta"] == pytest.approx(0.2)
    # A run against itself differs by exactly zero in every replicate.
    same = paired_difference(run_a, run_a)["metrics"]["doc_exact"]
    assert (same["delta"], same["ci_low"], same["ci_high"]) == (0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="same labels"):
        paired_difference(run_a, run_b[::-1])


# --- diagnostic: check digits (outside the versioned metrics) --------------------------------------------


def test_check_digit_diagnostic_reads_spanish_and_eu_ids():
    assert has_valid_check_digit("B-1234567-4")  # CIF, separators dropped
    assert has_valid_check_digit("ES12345678Z")  # DNI with the ES prefix
    assert has_valid_check_digit("DE770560208")
    assert not has_valid_check_digit("B12345678")  # one digit misread
    assert not has_valid_check_digit("12345678A")
    assert not is_checkable_tax_id("GB123456789")  # no known check digit: left out, not counted wrong
    assert not is_checkable_tax_id(None)


def test_check_digit_diagnostic_counts_predictions_without_touching_metrics():
    # GOLD's supplier B12345678 fails its check digit; its customer 12345678Z holds it.
    score = _score(_label(), _prediction(GOLD))
    assert (score.tax_ids_checkable, score.tax_ids_check_digit_ok) == (2, 1)
    assert score.doc_exact
    foreign = copy.deepcopy(GOLD)
    foreign["customer"]["tax_id"] = "GB123456789"
    assert _score(_label(), _prediction(foreign)).tax_ids_checkable == 1
    metrics = aggregate([score], None, eur_per_usd=1.0)
    assert metrics["diagnostics"] == {"tax_id_check_digit_valid": 0.5, "tax_ids_checkable": 2}
    assert "tax_id_check_digit_valid" not in metrics["overall"]


def test_a_limited_run_is_scored_on_the_documents_it_ran(tmp_path):
    labels = [_label("d0"), _label("d1"), _label("d2")]
    (tmp_path / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in labels))
    (tmp_path / "predictions.jsonl").write_text(json.dumps(_prediction(GOLD, "d0")) + "\n")
    metrics = score_split(tmp_path / "predictions.jsonl", tmp_path / "labels.jsonl", tmp_path / "eval", limit=1)
    assert (metrics["n_docs"], metrics["n_missing_predictions"]) == (1, 0)
    assert metrics["headline"]["metrics"]["doc_exact"]["value"] == 1.0
