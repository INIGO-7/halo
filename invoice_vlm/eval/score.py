"""CLI: score a predictions.jsonl against a labels.jsonl and write metrics.json, summary.md, per_doc.jsonl.

python -m invoice_vlm.eval.score --predictions <run>/predictions.jsonl --labels <split>/labels.jsonl --out <dir>
"""

import argparse
import json
import logging
import math
from pathlib import Path

from invoice_vlm.eval.aggregation import aggregate
from invoice_vlm.eval.contracts import resolve_contract
from invoice_vlm.eval.records import RUN_METADATA_NAME, file_sha256, label_metadata, load_labels, load_predictions
from invoice_vlm.eval.report import render_markdown
from invoice_vlm.eval.scoring import score_document

logger = logging.getLogger(__name__)

DEFAULT_EUR_PER_USD = 0.86


def _json_safe(value):
    """NaN becomes null so metrics.json is strict JSON."""
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    return value


def score_split(
    predictions_path: Path,
    labels_path: Path,
    out_dir: Path,
    train_labels_path: Path | None = None,
    eur_per_usd: float = DEFAULT_EUR_PER_USD,
    limit: int | None = None,
) -> dict:
    """Score one split (its first `limit` documents, as the runner ran them), write the three outputs to
    `out_dir` and return the metrics dict."""
    labels = load_labels(labels_path)[:limit]
    predictions = load_predictions(predictions_path, {r["id"] for r in labels})
    contract = resolve_contract(labels)
    scores = [score_document(label, predictions.get(label["id"]), contract) for label in labels]
    train_families = None
    if train_labels_path is not None:
        train_families = {label_metadata(r).get("template_family") for r in load_labels(train_labels_path)} - {None}
    run_meta_path = predictions_path.parent / RUN_METADATA_NAME
    run_meta = json.loads(run_meta_path.read_text()) if run_meta_path.exists() else {}
    metrics = {
        "eval_version": contract.eval_version,
        "eval_status": contract.status,
        "schema_version": contract.schema_version,
        "model": run_meta.get("model", predictions_path.parent.name),
        "split": str(labels_path.parent.name),
        "limit": limit,
        "inputs": {
            "predictions": str(predictions_path),
            "predictions_sha256": file_sha256(predictions_path),
            "labels": str(labels_path),
            "labels_sha256": file_sha256(labels_path),
            "train_labels": str(train_labels_path) if train_labels_path else None,
        },
        "run": run_meta,
        **aggregate(scores, train_families, eur_per_usd),
    }
    metrics = _json_safe(metrics)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n")
    (out_dir / "summary.md").write_text(render_markdown(metrics))
    with (out_dir / "per_doc.jsonl").open("w") as f:
        for score in scores:
            f.write(json.dumps(score.to_json(), ensure_ascii=False) + "\n")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--train-labels", type=Path, help="enables the seen/new template breakdown")
    parser.add_argument("--eur-per-usd", type=float, default=DEFAULT_EUR_PER_USD)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    metrics = score_split(args.predictions, args.labels, args.out, args.train_labels, args.eur_per_usd)
    headline = metrics["headline"]["metrics"]["doc_exact"]
    logger.info(
        "doc_exact %.3f [%.3f, %.3f] over %d documents; outputs in %s",
        headline["value"],
        headline["ci_low"],
        headline["ci_high"],
        metrics["n_docs"],
        args.out,
    )


if __name__ == "__main__":
    main()
