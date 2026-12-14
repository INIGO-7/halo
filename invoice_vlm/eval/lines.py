"""Line-item matching between a prediction and its label (Hungarian assignment) and line counts."""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from invoice_vlm.eval.normalization import amounts_match, normalize_text, similarity

LINE_MATCH_MIN_SIMILARITY = 0.7
# Breaks ties between equally described lines (repeated items) in favour of the pair whose amounts agree.
_AMOUNT_TIEBREAK = 0.01


@dataclass(frozen=True)
class LineCounts:
    """Counts for one document: matched pairs, predicted and gold lines, matched pairs with the right amount."""

    matched: int
    predicted: int
    gold: int
    amount_correct: int


def _description(line) -> str:
    return normalize_text(line.get("description")) if isinstance(line, dict) else ""


def _amount(line):
    return line.get("amount") if isinstance(line, dict) else None


def match_lines(pred_lines, gold_lines) -> LineCounts:
    """Assign predicted to gold lines minimizing the summed cost `1 - description similarity`.

    Similarity is `normalization.similarity` on `normalize_text` descriptions. A pair counts as matched
    only when its similarity is at least LINE_MATCH_MIN_SIMILARITY; an unmatched predicted line is a false
    positive and an unmatched gold line a false negative.
    """
    pred_lines = pred_lines if isinstance(pred_lines, list) else []
    if not pred_lines or not gold_lines:
        return LineCounts(0, len(pred_lines), len(gold_lines), 0)
    pred_desc = [_description(p) for p in pred_lines]
    gold_desc = [_description(g) for g in gold_lines]
    sim = np.array([[similarity(p, g) for g in gold_desc] for p in pred_desc])
    amount_ok = np.array([[amounts_match(_amount(p), _amount(g)) for g in gold_lines] for p in pred_lines])
    rows, cols = linear_sum_assignment(1.0 - sim + _AMOUNT_TIEBREAK * ~amount_ok)
    kept = sim[rows, cols] >= LINE_MATCH_MIN_SIMILARITY
    return LineCounts(
        matched=int(kept.sum()),
        predicted=len(pred_lines),
        gold=len(gold_lines),
        amount_correct=int((kept & amount_ok[rows, cols]).sum()),
    )


def prf(matched: int, predicted: int, gold: int) -> tuple[float, float, float]:
    """Precision, recall and F1; a ratio with an empty denominator is 1.0 when both sides are empty."""
    precision = matched / predicted if predicted else float(gold == 0)
    recall = matched / gold if gold else float(predicted == 0)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1
