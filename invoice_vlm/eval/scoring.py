"""Scores one prediction against its label: validity, per-field accuracy, lines, doc_exact, arithmetic."""

from dataclasses import asdict, dataclass
from decimal import Decimal

from invoice_vlm.eval.arithmetic import is_arith_consistent
from invoice_vlm.eval.contracts import NO_INVOICE, EvalContract
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.eval.lines import match_lines
from invoice_vlm.eval.normalization import (
    amounts_match,
    has_valid_check_digit,
    is_checkable_tax_id,
    optional_amounts_match,
    parse_amount,
)
from invoice_vlm.eval.records import label_metadata

# Tax-row figure -> comparator; the surcharge is absent on most rows, written null or zero.
TAX_ROW_FIELDS = {
    "vat_rate": amounts_match,
    "base": amounts_match,
    "vat_amount": amounts_match,
    "surcharge_rate": optional_amounts_match,
    "surcharge_amount": optional_amounts_match,
}


@dataclass(frozen=True)
class DocScore:
    """Everything the aggregate needs about one document."""

    id: str
    channel: str
    template_family: str
    regime: str
    n_lines: int
    extraction_rule: str | None
    json_parsed: bool
    json_valid: bool
    fields: dict[str, bool]
    lines_matched: int
    lines_predicted: int
    lines_gold: int
    lines_amount_correct: int
    doc_exact: bool
    doc_exact_valid: bool
    arith_consistent: bool
    label_arith_consistent: bool
    input_tokens: int | None
    output_tokens: int | None
    latency_s: float | None
    cost_usd: float | None
    error: str | None
    # Diagnostic, outside the versioned metrics: predicted supplier/customer IDs with a known check-digit
    # form, and how many of them hold it.
    tax_ids_checkable: int = 0
    tax_ids_check_digit_ok: int = 0
    # Defaults read per_doc.jsonl files written before eval_version 2.
    eval_version: int = 1
    gold_document_type: str = "unknown"
    pred_document_type: str | None = None
    currency: str | None = None
    # A label marked `illegible`: scored, but kept out of every aggregate and reported apart.
    illegible: bool = False

    def to_json(self) -> dict:
        return asdict(self)


def _get(doc, path):
    for key in path:
        if not isinstance(doc, dict):
            return None
        doc = doc.get(key)
    return doc


def _tax_row_key(row) -> tuple:
    def number(name):
        value = parse_amount(row.get(name)) if isinstance(row, dict) else None
        return value if value is not None else Decimal(-1)

    return number("vat_rate"), number("surcharge_rate"), number("base")


def tax_breakdowns_match(pred, gold) -> bool:
    """Same number of rows and, after sorting both by (vat_rate, surcharge_rate, base), every row's five
    figures match (TAX_ROW_FIELDS)."""
    if not isinstance(pred, list) or len(pred) != len(gold):
        return False
    pairs = zip(sorted(pred, key=_tax_row_key), sorted(gold, key=_tax_row_key), strict=True)
    return all(
        isinstance(p, dict) and all(match(p.get(f), g.get(f)) for f, match in TAX_ROW_FIELDS.items()) for p, g in pairs
    )


def _adds_up(doc, contract: EvalContract) -> bool:
    """`is_arith_consistent` under the contract's total formula; a no_factura holds no figures to add up and
    is consistent when it carries none."""
    if contract.routes_no_invoice and isinstance(doc, dict) and doc.get("document_type") == NO_INVOICE:
        return doc.get("total") is None and not doc.get("lines") and not doc.get("tax_breakdown")
    return is_arith_consistent(doc, contract.other_charges_in_total)


def score_document(label: dict, prediction: dict | None, contract: EvalContract) -> DocScore:
    """Score one labels.jsonl record against its predictions.jsonl record (None when the id is missing).

    Fields are read from any parsed object, schema-valid or not, so a model is not zeroed on every field for
    one off-schema value; `json_valid` and `doc_exact_valid` carry the strict view. With no parsed object
    every field is wrong. A no_factura label (schema v2) is doc_exact when the predicted type matches: its
    other fields are all null, and routing it is the whole task.
    """
    prediction = prediction or {}
    gold = label["label"]
    metadata = label_metadata(label)
    extraction = extract_json(prediction.get("raw"), contract.schema_path)
    pred = extraction.obj
    fields = {
        name: comparator(_get(pred, path), _get(gold, path)) for name, (path, comparator) in contract.fields.items()
    }
    fields["tax_breakdown"] = tax_breakdowns_match(_get(pred, ("tax_breakdown",)), gold["tax_breakdown"])
    if pred is None:
        # A field whose label is null must not be credited to an output that holds no object at all.
        fields = dict.fromkeys(fields, False)
    line_counts = match_lines(_get(pred, ("lines",)), gold["lines"])
    if contract.routes_no_invoice and gold["document_type"] == NO_INVOICE:
        doc_exact = fields["document_type"]
    else:
        doc_exact = all(fields[name] for name in contract.critical_fields)
    predicted_ids = [_get(pred, (party, "tax_id")) for party in ("supplier", "customer")]
    checkable = [tax_id for tax_id in predicted_ids if is_checkable_tax_id(tax_id)]
    pred_type = _get(pred, ("document_type",))
    return DocScore(
        id=label["id"],
        channel=metadata.get("channel") or "unknown",
        template_family=metadata.get("template_family") or "unknown",
        regime=metadata.get("regime") or "unknown",
        n_lines=len(gold["lines"]),
        extraction_rule=extraction.rule,
        json_parsed=pred is not None,
        json_valid=extraction.schema_valid,
        fields=fields,
        lines_matched=line_counts.matched,
        lines_predicted=line_counts.predicted,
        lines_gold=line_counts.gold,
        lines_amount_correct=line_counts.amount_correct,
        doc_exact=doc_exact,
        doc_exact_valid=doc_exact and extraction.schema_valid,
        arith_consistent=_adds_up(pred, contract),
        label_arith_consistent=_adds_up(gold, contract),
        input_tokens=prediction.get("input_tokens"),
        output_tokens=prediction.get("output_tokens"),
        latency_s=prediction.get("latency_s"),
        cost_usd=prediction.get("cost_usd"),
        error=prediction.get("error") if prediction else "missing prediction",
        tax_ids_checkable=len(checkable),
        tax_ids_check_digit_ok=sum(has_valid_check_digit(tax_id) for tax_id in checkable),
        eval_version=contract.eval_version,
        gold_document_type=gold["document_type"],
        pred_document_type=pred_type if isinstance(pred_type, str) else None,
        currency=gold.get("currency"),
        illegible=metadata.get("illegible") is True,
    )
