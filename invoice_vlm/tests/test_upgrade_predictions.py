"""Upgrading a v1 run to schema v2: the parsed object changes only in `schema_version` and `other_charges`,
the result scores under the v2 contract, and the run records the conversion."""

import json

import pytest

from invoice_vlm.eval.contracts import CONTRACTS
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.eval.records import PREDICTIONS_NAME, RUN_METADATA_NAME, read_jsonl
from invoice_vlm.eval.scoring import score_document
from invoice_vlm.eval.upgrade_predictions import upgrade_prediction, upgrade_run
from invoice_vlm.tests.test_eval_contract_v2 import INVOICE, NO_INVOICE

V1_PREDICTION = {k: v for k, v in INVOICE.items() if k != "other_charges"} | {
    "schema_version": "1",
    "total": "111.00",
}
V2_GOLD = {**INVOICE, "other_charges": None, "total": "111.00"}


def _record(doc_id, raw):
    return {"id": doc_id, "raw": raw, "error": None}


def test_only_the_version_and_other_charges_change():
    raw = "<think>leo la factura</think>```json\n" + json.dumps(V1_PREDICTION) + "\n```"
    assert extract_json(raw, CONTRACTS["1"].schema_path).schema_valid
    upgraded = upgrade_prediction(_record("d1", raw))
    obj = json.loads(upgraded["raw"])
    assert obj == V1_PREDICTION | {"schema_version": "2", "other_charges": None}
    assert upgraded["raw_v1"] == raw
    assert extract_json(upgraded["raw"], CONTRACTS["2"].schema_path).schema_valid
    unparsed = _record("d2", "no hay json")
    assert upgrade_prediction(unparsed) == unparsed


def test_an_upgraded_v1_model_scores_on_invoices_and_misses_every_no_factura():
    upgraded = upgrade_prediction(_record("d1", json.dumps(V1_PREDICTION)))
    label = {"id": "d1", "image": "d1.png", "label": V2_GOLD, "channel": "digital"}
    assert score_document(label, upgraded, CONTRACTS["2"]).doc_exact
    routed = score_document({**label, "label": NO_INVOICE}, upgraded, CONTRACTS["2"])
    assert not routed.doc_exact and routed.pred_document_type == "factura"


def test_the_run_records_the_conversion_and_is_never_overwritten(tmp_path):
    run, out = tmp_path / "v1", tmp_path / "v2"
    run.mkdir()
    records = [_record("d1", json.dumps(V1_PREDICTION)), _record("d2", None)]
    (run / PREDICTIONS_NAME).write_text("".join(json.dumps(r) + "\n" for r in records))
    (run / RUN_METADATA_NAME).write_text(json.dumps({"model": "sft-v1", "prompt": "prompt_v1.txt"}))
    before = (run / PREDICTIONS_NAME).read_text()
    meta = upgrade_run(run, out)
    assert meta["model"] == "sft-v1"
    assert meta["conversion"]["applied"] == "schema_v1_to_v2"
    assert (meta["conversion"]["n_upgraded"], meta["conversion"]["n_unparsed"]) == (1, 1)
    assert json.loads((out / RUN_METADATA_NAME).read_text()) == meta
    assert [r["id"] for r in read_jsonl(out / PREDICTIONS_NAME)] == ["d1", "d2"]
    assert (run / PREDICTIONS_NAME).read_text() == before
    with pytest.raises(FileExistsError):
        upgrade_run(run, out)
