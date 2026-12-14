"""The one command that scores a model: run it over a split, then score the predictions.

python -m invoice_vlm.score_model --model <models.json entry> --labels <split>/labels.jsonl --out <dir> [...]
Writes <dir>/predictions.jsonl, <dir>/run.json and <dir>/eval/{metrics.json,summary.md,per_doc.jsonl}.
A model served by vLLM (base Qwen3.5-9B or a trained adapter) is reached with --base-url <server>/v1.
"""

import argparse
import asyncio
import logging
from pathlib import Path

from invoice_vlm.eval.records import PREDICTIONS_NAME
from invoice_vlm.eval.score import DEFAULT_EUR_PER_USD, score_split
from invoice_vlm.inference.runner import add_model_arguments, resolve_prompt_path, run_model, spec_from_arguments

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_model_arguments(parser)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--train-labels", type=Path, help="enables the seen/new template breakdown")
    parser.add_argument("--eur-per-usd", type=float, default=DEFAULT_EUR_PER_USD)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    spec = spec_from_arguments(args)
    prompt_path = resolve_prompt_path(args)
    asyncio.run(run_model(spec, args.labels, args.out, args.concurrency, args.limit, prompt_path))
    metrics = score_split(
        args.out / PREDICTIONS_NAME, args.labels, args.out / "eval", args.train_labels, args.eur_per_usd, args.limit
    )
    head = metrics["headline"]["metrics"]["doc_exact"]
    logger.info(
        "%s: doc_exact %.3f [%.3f, %.3f] on %d documents; summary in %s",
        spec.name,
        head["value"],
        head["ci_low"],
        head["ci_high"],
        metrics["n_docs"],
        args.out / "eval" / "summary.md",
    )


if __name__ == "__main__":
    main()
