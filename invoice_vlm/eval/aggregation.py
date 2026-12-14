"""Aggregates per-document scores: overall metrics, breakdowns, the channel-weighted headline with a
bootstrap confidence interval, and cost/latency."""

from collections.abc import Callable, Sequence

import numpy as np

from invoice_vlm.eval.contracts import CONTRACTS_BY_EVAL_VERSION, NO_INVOICE
from invoice_vlm.eval.lines import prf
from invoice_vlm.eval.scoring import DocScore

CHANNEL_WEIGHTS = {"digital": 0.7, "scan": 0.2, "photo": 0.1}
BOOTSTRAP_REPLICATES = 1000
BOOTSTRAP_SEED = 0
CONFIDENCE = 0.95
HEADLINE_METRICS = ("doc_exact", "doc_exact_valid", "json_valid", "arith_consistent", "field_accuracy", "line_f1")
N_LINES_BUCKETS = ((0, 0, "0"), (1, 3, "1-3"), (4, 10, "4-10"), (11, 25, "11-25"), (26, None, "26+"))
_RATE_ATTRS = (
    "json_parsed",
    "json_valid",
    "doc_exact",
    "doc_exact_valid",
    "arith_consistent",
    "label_arith_consistent",
)

_DOC_METRICS = ("field_accuracy", "line_precision", "line_recall", "line_f1", "line_amount_accuracy")


def field_names(scores: Sequence[DocScore]) -> tuple[str, ...]:
    """The scored fields of a split, the same for every document under one contract."""
    return tuple(scores[0].fields) if scores else ()


class _Columns:
    """Per-document scores as numpy columns, so a metric is a function of an index array."""

    def __init__(self, scores: Sequence[DocScore]):
        self.field_names = field_names(scores)
        self.point_metrics = (*_RATE_ATTRS, *_DOC_METRICS, *(f"field.{name}" for name in self.field_names))
        self.rates = {name: np.array([getattr(s, name) for s in scores], dtype=float) for name in _RATE_ATTRS}
        self.fields = {name: np.array([s.fields[name] for s in scores], dtype=float) for name in self.field_names}
        self.rates["field_accuracy"] = np.mean(list(self.fields.values()), axis=0) if scores else np.array([])
        self.matched = np.array([s.lines_matched for s in scores])
        self.predicted = np.array([s.lines_predicted for s in scores])
        self.gold = np.array([s.lines_gold for s in scores])
        self.amount_correct = np.array([s.lines_amount_correct for s in scores])

    def metric(self, name: str, idx: np.ndarray) -> float:
        if name in self.rates:
            return float(self.rates[name][idx].mean())
        if name.startswith("field."):
            return float(self.fields[name.removeprefix("field.")][idx].mean())
        precision, recall, f1 = prf(
            int(self.matched[idx].sum()), int(self.predicted[idx].sum()), int(self.gold[idx].sum())
        )
        if name == "line_precision":
            return precision
        if name == "line_recall":
            return recall
        if name == "line_f1":
            return f1
        if name == "line_amount_accuracy":
            matched = int(self.matched[idx].sum())
            return int(self.amount_correct[idx].sum()) / matched if matched else float("nan")
        raise KeyError(name)


def _point_metrics(columns: _Columns, idx: np.ndarray) -> dict:
    return {"n": int(idx.size), **{name: columns.metric(name, idx) for name in columns.point_metrics}}


def _group_by(scores: Sequence[DocScore], key: Callable[[DocScore], str]) -> dict[str, np.ndarray]:
    groups: dict[str, list[int]] = {}
    for i, score in enumerate(scores):
        groups.setdefault(key(score), []).append(i)
    return {name: np.array(idx) for name, idx in sorted(groups.items())}


def _n_lines_bucket(score: DocScore) -> str:
    for low, high, name in N_LINES_BUCKETS:
        if score.n_lines >= low and (high is None or score.n_lines <= high):
            return name
    raise AssertionError(score.n_lines)


def resolve_channel_weights(channels: set[str]) -> dict[str, float]:
    """CHANNEL_WEIGHTS restricted to the channels present and renormalized to sum to 1.

    Raises ValueError on a channel CHANNEL_WEIGHTS does not know, so a mislabeled split cannot be weighted.
    """
    unknown = channels - set(CHANNEL_WEIGHTS)
    if unknown:
        raise ValueError(f"channels {sorted(unknown)} have no weight in CHANNEL_WEIGHTS {CHANNEL_WEIGHTS}")
    total = sum(CHANNEL_WEIGHTS[c] for c in channels)
    return {c: CHANNEL_WEIGHTS[c] / total for c in sorted(channels)}


def _weighted_headline(columns: _Columns, by_channel: dict[str, np.ndarray]) -> dict:
    """Channel-weighted metrics with a percentile bootstrap CI, resampling documents within each channel."""
    weights = resolve_channel_weights(set(by_channel))
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    replicates = {name: np.empty(BOOTSTRAP_REPLICATES) for name in HEADLINE_METRICS}
    for r in range(BOOTSTRAP_REPLICATES):
        resampled = {c: rng.choice(idx, size=idx.size, replace=True) for c, idx in by_channel.items()}
        for name in HEADLINE_METRICS:
            replicates[name][r] = sum(weights[c] * columns.metric(name, resampled[c]) for c in weights)
    alpha = (1 - CONFIDENCE) / 2
    return {
        "channel_weights": weights,
        "bootstrap": {"replicates": BOOTSTRAP_REPLICATES, "seed": BOOTSTRAP_SEED, "confidence": CONFIDENCE},
        "metrics": {
            name: {
                "value": sum(weights[c] * columns.metric(name, by_channel[c]) for c in weights),
                "ci_low": float(np.nanquantile(replicates[name], alpha)),
                "ci_high": float(np.nanquantile(replicates[name], 1 - alpha)),
            }
            for name in HEADLINE_METRICS
        },
    }


def _cost(scores: Sequence[DocScore], eur_per_usd: float) -> dict:
    def stats(values):
        present = np.array([v for v in values if v is not None], dtype=float)
        if not present.size:
            return {"n": 0}
        return {
            "n": int(present.size),
            "mean": float(present.mean()),
            "p50": float(np.quantile(present, 0.5)),
            "p95": float(np.quantile(present, 0.95)),
        }

    cost = stats([s.cost_usd for s in scores])
    per_1000 = cost.get("mean", float("nan")) * 1000
    return {
        "input_tokens": stats([s.input_tokens for s in scores]),
        "output_tokens": stats([s.output_tokens for s in scores]),
        "latency_s": stats([s.latency_s for s in scores]),
        "cost_usd_per_doc": cost,
        "usd_per_1000_docs": per_1000,
        "eur_per_1000_docs": per_1000 * eur_per_usd,
        "eur_per_usd": eur_per_usd,
    }


def _tax_id_check_digits(scores: Sequence[DocScore]) -> dict:
    """Share of predicted checkable NIF/CIF/VAT numbers whose check digit holds; outside the versioned metrics."""
    checkable = sum(s.tax_ids_checkable for s in scores)
    valid = sum(s.tax_ids_check_digit_ok for s in scores)
    return {
        "tax_id_check_digit_valid": valid / checkable if checkable else float("nan"),
        "tax_ids_checkable": checkable,
    }


def _routing(scores: Sequence[DocScore]) -> dict:
    """no_factura as a routing decision: precision and recall over documents, and the invoices wrongly sent
    away (`false_no_factura`, out of the labelled invoices), which leave the books and are reported apart."""
    gold = np.array([s.gold_document_type == NO_INVOICE for s in scores])
    pred = np.array([s.pred_document_type == NO_INVOICE for s in scores])
    true_pos, invoices = int((gold & pred).sum()), int((~gold).sum())
    false_no_invoice = int((~gold & pred).sum())
    return {
        "n_gold_no_factura": int(gold.sum()),
        "n_pred_no_factura": int(pred.sum()),
        "no_factura_precision": true_pos / pred.sum() if pred.any() else float("nan"),
        "no_factura_recall": true_pos / gold.sum() if gold.any() else float("nan"),
        "n_false_no_factura": false_no_invoice,
        "false_no_factura_rate": false_no_invoice / invoices if invoices else float("nan"),
    }


def _legible(scores: Sequence[DocScore]) -> list[DocScore]:
    return [s for s in scores if not s.illegible]


def paired_difference(scores_a: Sequence[DocScore], scores_b: Sequence[DocScore]) -> dict:
    """Channel-weighted B − A on the same documents, with a paired percentile bootstrap CI: each replicate
    resamples documents within each channel and scores both runs on that one resample.

    Illegible documents are left out, as in `aggregate`. Raises ValueError when the two runs do not cover the
    same document ids in the same order.
    """
    scores_a, scores_b = _legible(scores_a), _legible(scores_b)
    if [s.id for s in scores_a] != [s.id for s in scores_b]:
        raise ValueError("paired comparison needs both runs scored on the same labels in the same order")
    columns_a, columns_b = _Columns(scores_a), _Columns(scores_b)
    if columns_a.field_names != columns_b.field_names:
        raise ValueError("paired comparison needs both runs scored under one eval contract")
    names = (*HEADLINE_METRICS, *(f"field.{name}" for name in columns_a.field_names))
    by_channel = _group_by(scores_a, lambda s: s.channel)
    weights = resolve_channel_weights(set(by_channel))

    def weighted(columns: _Columns, name: str, groups: dict[str, np.ndarray]) -> float:
        return sum(weights[c] * columns.metric(name, groups[c]) for c in weights)

    rng = np.random.default_rng(BOOTSTRAP_SEED)
    replicates = {name: np.empty(BOOTSTRAP_REPLICATES) for name in names}
    for r in range(BOOTSTRAP_REPLICATES):
        resampled = {c: rng.choice(idx, size=idx.size, replace=True) for c, idx in by_channel.items()}
        for name in names:
            replicates[name][r] = weighted(columns_b, name, resampled) - weighted(columns_a, name, resampled)
    alpha = (1 - CONFIDENCE) / 2
    a_exact = columns_a.rates["doc_exact"].astype(bool)
    b_exact = columns_b.rates["doc_exact"].astype(bool)
    return {
        "n_docs": len(scores_a),
        "channel_weights": weights,
        "bootstrap": {"replicates": BOOTSTRAP_REPLICATES, "seed": BOOTSTRAP_SEED, "confidence": CONFIDENCE},
        "doc_exact_discordant": {"a_only": int((a_exact & ~b_exact).sum()), "b_only": int((b_exact & ~a_exact).sum())},
        "metrics": {
            name: {
                "a": weighted(columns_a, name, by_channel),
                "b": weighted(columns_b, name, by_channel),
                "delta": weighted(columns_b, name, by_channel) - weighted(columns_a, name, by_channel),
                "ci_low": float(np.nanquantile(replicates[name], alpha)),
                "ci_high": float(np.nanquantile(replicates[name], 1 - alpha)),
            }
            for name in names
        },
    }


def aggregate(scores: Sequence[DocScore], train_template_families: set[str] | None, eur_per_usd: float) -> dict:
    """All metrics for one scored split; `train_template_families` enables the seen/new template breakdown.

    Documents labelled illegible are left out of every metric; `illegible` reports their count and doc_exact.
    """
    illegible = [s for s in scores if s.illegible]
    scores = _legible(scores)
    if not scores:
        raise ValueError("no legible documents to aggregate")
    columns = _Columns(scores)
    everything = np.arange(len(scores))
    by_channel = _group_by(scores, lambda s: s.channel)
    breakdowns = {
        "channel": by_channel,
        "regime": _group_by(scores, lambda s: s.regime),
        "n_lines": _group_by(scores, _n_lines_bucket),
    }
    eval_versions = {s.eval_version for s in scores}
    if len(eval_versions) != 1:
        raise ValueError(f"scores mix eval versions {sorted(eval_versions)}")
    contract = CONTRACTS_BY_EVAL_VERSION[eval_versions.pop()]
    if contract.routes_no_invoice:
        breakdowns["document_type"] = _group_by(scores, lambda s: s.gold_document_type)
        if any(s.currency not in ("EUR", None) for s in scores):
            breakdowns["currency"] = _group_by(scores, lambda s: s.currency or "null")
    if train_template_families is not None:
        breakdowns["template"] = _group_by(
            scores, lambda s: "seen" if s.template_family in train_template_families else "new"
        )
    return {
        "n_docs": len(scores),
        "n_missing_predictions": sum(s.error == "missing prediction" for s in scores),
        "n_errors": sum(s.error is not None for s in scores),
        "extraction_rules": {
            str(rule): sum(s.extraction_rule == rule for s in scores) for rule in ("raw", "fence", "braces", None)
        },
        "headline": _weighted_headline(columns, by_channel),
        "overall": _point_metrics(columns, everything),
        "breakdowns": {
            name: {group: _point_metrics(columns, idx) for group, idx in groups.items()}
            for name, groups in breakdowns.items()
        },
        "cost": _cost(scores, eur_per_usd),
        "diagnostics": _tax_id_check_digits(scores),
        **({"routing": _routing(scores)} if contract.routes_no_invoice else {}),
        **(
            {"illegible": {"n": len(illegible), "doc_exact": float(np.mean([s.doc_exact for s in illegible]))}}
            if illegible
            else {}
        ),
    }
