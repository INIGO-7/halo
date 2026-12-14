"""CLI: throughput and latency of one served model at several concurrencies, in one warm server.

python -m invoice_vlm.inference.throughput --model qwen3.5-9b-modal --adapter <dir> --prompt <file> \
    --labels <split>/labels.jsonl --passes 1 8 32 --docs 40 120 300 --gpu H200 --usd-per-gpu-hour 4.99 --out t.json
Each pass sends the split's first N documents at its concurrency; the cold start is excluded and reported apart.
"""

import argparse
import asyncio
import json
import logging
import time
from pathlib import Path

import numpy as np

from invoice_vlm.eval.records import load_labels, resolve_image_path
from invoice_vlm.inference.backends import complete, open_transport
from invoice_vlm.inference.runner import add_model_arguments, resolve_prompt_path, spec_from_arguments

logger = logging.getLogger(__name__)


async def _pass(transport, spec, labels_path, records, prompt, concurrency) -> dict:
    semaphore = asyncio.Semaphore(concurrency)
    latencies, output_tokens, input_tokens = [], [], []

    async def one(record):
        async with semaphore:
            start = time.perf_counter()
            completion = await complete(transport, spec, resolve_image_path(labels_path, record), prompt)
            latencies.append(time.perf_counter() - start)
            output_tokens.append(completion.output_tokens)
            input_tokens.append(completion.input_tokens)

    start = time.perf_counter()
    await asyncio.gather(*(one(r) for r in records))
    wall_s = time.perf_counter() - start
    usd_per_hour = spec.usd_per_gpu_hour or 0.0
    return {
        "concurrency": concurrency,
        "n_docs": len(records),
        "wall_s": round(wall_s, 1),
        "docs_per_hour": round(len(records) / wall_s * 3600),
        "latency_s_mean": round(float(np.mean(latencies)), 2),
        "latency_s_p95": round(float(np.percentile(latencies, 95)), 2),
        "input_tokens_mean": round(float(np.mean(input_tokens))),
        "output_tokens_mean": round(float(np.mean(output_tokens))),
        "usd_per_1000_docs": round(usd_per_hour * wall_s / 3600 / len(records) * 1000, 3),
    }


async def measure(spec, labels_path: Path, prompt: str, plan: list[tuple[int, int]]) -> dict:
    """One pass per (concurrency, documents) in a single warm server; returns the cold start and the passes."""
    labels = load_labels(labels_path)
    opened = time.perf_counter()
    async with open_transport(spec) as transport:
        startup_s = time.perf_counter() - opened
        passes = []
        for concurrency, n_docs in plan:
            passes.append(await _pass(transport, spec, labels_path, labels[:n_docs], prompt, concurrency))
            logger.info("%s", passes[-1])
    return {
        "gpu": spec.gpu,
        "usd_per_gpu_hour": spec.usd_per_gpu_hour,
        "startup_s": round(startup_s, 1),
        "passes": passes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_model_arguments(parser)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--docs", type=int, nargs="+", required=True, help="documents per pass, one per --concurrency")
    parser.add_argument("--passes", type=int, nargs="+", required=True, help="concurrency of each pass")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if len(args.docs) != len(args.passes):
        parser.error("--docs and --passes need one value per pass")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    spec = spec_from_arguments(args)
    prompt = resolve_prompt_path(args).read_text().strip()
    result = asyncio.run(measure(spec, args.labels, prompt, list(zip(args.passes, args.docs, strict=True))))
    args.out.write_text(json.dumps({"model": spec.name, "adapter": spec.adapter, **result}, indent=2) + "\n")


if __name__ == "__main__":
    main()
