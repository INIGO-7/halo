"""Visibility check: every label field must appear on the rendered page in its printed form.

Needles come from the same formatter the templates use (formats.py), and are searched in the PDF's text layer of
page one; numbers match only as whole numbers, so ``234,56`` does not match inside ``1.234,56``. The check also
returns where one printed occurrence of every field sits, so degradation can crop and downscale around it.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from invoice_vlm.gen.formats import format_date, issuer_tax_id_style, number_style, printed_tax_id
from invoice_vlm.gen.semantic import Document

DOCUMENT_TYPE_WORDS = {
    "factura": ("factura", "invoice"),
    "rectificativa": ("rectificativa", "abono"),
    "factura_simplificada": ("simplificada",),
}
CURRENCY_MARKS = {"EUR": ("€", "EUR", "euros"), "USD": ("USD", "$"), "GBP": ("GBP", "£"), "CHF": ("CHF",)}
REGIME_WORDS = {
    "exento": ("exent",),
    "inversion_sujeto_pasivo": ("sujeto pasivo", "reverse charge"),
    "no_sujeto": ("no sujet", "not applicable", "outside the scope"),
    "intracomunitaria": ("intracomunitaria",),
}


@dataclass(frozen=True)
class FieldCheck:
    """``missing`` label fields; otherwise ``keep_box``, the pixel box (x0, y0, x1, y1) holding one printed
    occurrence of every field, ``field_boxes`` the boxes of every occurrence of every field (one per line it spans), and
    ``min_char_px``, the smallest character height among those occurrences; ``field_spans`` maps each found field to
    the (start, end) spans in the page text of all its occurrences."""

    missing: list[str]
    keep_box: tuple[float, float, float, float] | None
    min_char_px: float | None
    field_boxes: tuple[tuple[float, float, float, float], ...] = ()
    field_spans: dict[str, tuple[tuple[int, int], ...]] = field(default_factory=dict)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _indexed(text: str, fold: bool, spaces: bool = True) -> tuple[str, list[int]]:
    """``normalize_text`` of ``text`` (case-folded with ``fold``, every space dropped without ``spaces``) and, per
    output character, its index in ``text``."""
    out: list[str] = []
    index: list[int] = []
    space = False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch):
            if c.isspace():
                space = bool(out)
                continue
            if space and spaces:
                out.append(" ")
                index.append(i)
                space = False
            for f in c.casefold() if fold else c:
                out.append(f)
                index.append(i)
    return "".join(out), index


def printed_needles(doc: Document, params: dict) -> list[tuple[str, str, bool]]:
    """(label field, printed text, is a number) for every non-null label field of ``doc`` as laid out by ``params``."""
    num = number_style(params, doc.document_type).number
    if doc.document_type == "no_factura":
        return []
    needles = [
        ("invoice_number", doc.invoice_number, False),
        ("issue_date", format_date(doc.issue_date, params["date_format"]), False),
        ("supplier.name", doc.supplier.name, False),
        ("supplier.tax_id", printed_tax_id(doc.supplier, issuer_tax_id_style(params)), False),
        ("total", num(doc.totals.total), True),
    ]
    needles = [n for n in needles if n[0] not in doc.unprinted]
    if doc.customer is not None:
        needles += [
            ("customer.name", doc.customer.name, False),
            ("customer.tax_id", printed_tax_id(doc.customer, params["tax_id_style"]), False),
        ]
    for i, ln in enumerate(doc.lines):
        needles += [
            (f"lines[{i}].description", ln.description, False),
            (f"lines[{i}].amount", num(ln.amount), True),
        ]
        for part, value in (("quantity", ln.quantity), ("unit_price", ln.unit_price), ("vat_rate", ln.vat_rate)):
            if f"lines.{part}" not in doc.unprinted:
                needles.append((f"lines[{i}].{part}", num(value), True))
        if ln.discount_pct is not None:
            needles.append((f"lines[{i}].discount_pct", num(ln.discount_pct), True))
    for i, r in enumerate(() if "tax_breakdown" in doc.unprinted else doc.totals.tax_rows):
        needles += [
            (f"tax_breakdown[{i}].vat_rate", num(r.vat_rate), True),
            (f"tax_breakdown[{i}].base", num(r.base), True),
            (f"tax_breakdown[{i}].vat_amount", num(r.vat_amount), True),
        ]
        if r.surcharge_rate is not None:
            needles += [
                (f"tax_breakdown[{i}].surcharge_rate", num(r.surcharge_rate), True),
                (f"tax_breakdown[{i}].surcharge_amount", num(r.surcharge_amount), True),
            ]
    if doc.withholding_rate is not None:
        needles += [
            ("withholding.rate", num(doc.withholding_rate), True),
            ("withholding.amount", num(doc.totals.withholding_amount), True),
        ]
    if doc.totals.supplied_total is not None:
        needles.append(("supplied_expenses", num(doc.totals.supplied_total), True))
    if doc.totals.other_total is not None:
        needles.append(("other_charges", num(doc.totals.other_total), True))
    return needles


def _find_all(text: str, needle: str, mode: str) -> list[tuple[int, int]]:
    """Spans of ``needle`` in ``text``: case-folded for ``text``, verbatim for ``exact``, a whole number for
    ``number``."""
    needle = normalize_text(needle)
    if mode != "number":
        needle = needle.casefold() if mode == "text" else needle
        return [(m.start(), m.end()) for m in re.finditer(re.escape(needle), text)] if needle else []
    return [m.span() for m in re.finditer(rf"(?<!\d)(?<!\d[.,]){re.escape(needle)}(?![.,]?\d)", text)]


def _union(boxes: list) -> tuple[float, float, float, float]:
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _split_lines(boxes: list) -> list[list]:
    """``boxes`` in reading order, grouped where a box starts below the previous one's bottom (a new text line)."""
    lines: list[list] = []
    for b in boxes:
        if lines and b[1] < lines[-1][-1][3] and b[0] >= lines[-1][-1][0] - (b[3] - b[1]):
            lines[-1].append(b)
        else:
            lines.append([b])
    return lines


def check_fields(page_text: str, char_boxes: tuple, doc: Document, params: dict) -> FieldCheck:
    """Which label fields of ``doc`` the page does not show, and where the ones it shows are printed."""
    plain, plain_index = _indexed(page_text, fold=False)
    folded, folded_index = _indexed(page_text, fold=True)
    compact, compact_index = _indexed(page_text, fold=True, spaces=False)
    missing: list[str] = []
    spans: list[tuple[int, int]] = []
    every_span: list[tuple[int, int]] = []
    field_spans: dict[str, tuple[tuple[int, int], ...]] = {}

    def locate(name: str, candidates: list[tuple[str, str]]) -> None:
        for needle, mode in candidates:
            text, index = (folded, folded_index) if mode == "text" else (plain, plain_index)
            hits = _find_all(text, needle, mode)
            if not hits and mode == "text":
                # pdfium's text layer drops or adds spaces in letter-spaced capitals ("RECT I F ICAT IVA")
                text, index = compact, compact_index
                hits = _find_all(text, re.sub(r"\s+", "", needle), mode)
            found = [(index[a], index[b - 1] + 1) for a, b in hits]
            if found:
                spans.append(found[0])
                every_span.extend(found)
                field_spans[name] = tuple(found)
                return
        missing.append(name)

    label = doc.label()
    if label["document_type"] == "no_factura":
        spans.append((0, len(page_text)))  # nothing to read: keep the whole document legible
    else:
        for name, needle, is_number in printed_needles(doc, params):
            locate(name, [(needle, "number" if is_number else "text")])
        if params.get("doc_type_by_content") and "tax_breakdown" in doc.unprinted:
            missing.append("document_type")  # with no title to say so, only its VAT makes it an invoice
        elif not (label["document_type"] in ("factura", "factura_simplificada") and params.get("doc_type_by_content")):
            locate("document_type", [(word, "text") for word in DOCUMENT_TYPE_WORDS[label["document_type"]]])
        notes = label["regime_notes"]
        if notes is not None:
            locate("regime_notes", [(word, "text") for word in REGIME_WORDS[notes]])
        locate("currency", [(mark, "exact") for mark in CURRENCY_MARKS[label["currency"]]])
    if missing:
        return FieldCheck(missing, None, None)
    boxes = [b for start, end in spans for b in char_boxes[start:end] if b is not None]
    glyphs = [
        b for start, end in spans for ch, b in zip(page_text[start:end], char_boxes[start:end], strict=True)
        if b is not None and ch.isalnum()
    ]  # fmt: skip
    keep = _union(boxes)
    field_boxes = tuple(
        _union(line)
        for start, end in every_span
        for line in _split_lines([b for b in char_boxes[start:end] if b is not None])
    )
    return FieldCheck([], keep, min(b[3] - b[1] for b in glyphs), field_boxes, field_spans)
