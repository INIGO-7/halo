"""CLI: run a model from models.json over a labels.jsonl split and write predictions.jsonl and run.json.

python -m invoice_vlm.inference.runner --model mistral-large-4 --labels <split>/labels.jsonl --out <run dir> \
    --env-file <file holding MISTRAL_API_KEY=...>
A rerun into the same directory keeps finished documents and retries only missing or failed ones.
"""

import argparse
import asyncio
import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from invoice_vlm.eval.records import (
    PREDICTIONS_NAME,
    RUN_METADATA_NAME,
    file_sha256,
    load_labels,
    read_jsonl,
    resolve_image_path,
)
from invoice_vlm.inference.backends import (
    FatalRequestError,
    ModelSpec,
    RequestFailed,
    complete,
    open_transport,
    token_cost_usd,
)

logger = logging.getLogger(__name__)

MODELS_PATH = Path(__file__).resolve().parent / "models.json"
# prompt_v1 stays for models trained on it (SFT v1); every new run uses prompt_v2.
DEFAULT_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompt_v2.txt"
DEFAULT_CONCURRENCY = 4


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines (blank lines, `#` comments and an `export ` prefix allowed); values are never logged."""
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip().removeprefix("export ").strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def resolve_model_spec(name: str, overrides: dict, env: dict[str, str]) -> ModelSpec:
    """The models.json entry `name` with non-None CLI overrides applied and its API key read from `env`.

    Raises ValueError for an unknown name, a missing base URL or model id, a contributor-mode model id, an unset
    key variable, or `no_persist` on a backend other than modal_vllm (an outside API keeps what it receives).
    """
    registry = {k: v for k, v in json.loads(MODELS_PATH.read_text()).items() if not k.startswith("_")}
    if name not in registry:
        raise ValueError(f"unknown model {name!r}; models.json defines {sorted(registry)}")
    entry = {**registry[name], **{k: v for k, v in overrides.items() if v is not None}}
    for required in ("model",) if entry["backend"] == "modal_vllm" else ("base_url", "model"):
        if not entry.get(required):
            raise ValueError(f"model {name!r} needs --{required.replace('_', '-')}")
    if "contributor" in (entry.get("model") or ""):
        raise ValueError(
            f"model id {entry['model']!r} is a contributor mode, which hands the requests over for training; "
            "use the standard id"
        )
    served_only = [k for k in ("max_model_len", "gpu") if entry.get(k)]
    if served_only and entry["backend"] != "modal_vllm":
        raise ValueError(f"{served_only} apply to a modal_vllm model, and {name!r} is {entry['backend']!r}")
    if entry.get("no_persist") and entry["backend"] != "modal_vllm":
        raise ValueError(
            f"--no-persist needs a modal_vllm model, and {name!r} is {entry['backend']!r}: "
            "an outside API keeps its own copy of the request"
        )
    key_env = entry.pop("api_key_env", None)
    api_key = None
    if key_env:
        api_key = env.get(key_env)
        if not api_key:
            raise ValueError(f"model {name!r} reads its key from {key_env}, which is not set (use --env-file)")
    return ModelSpec(name=name, api_key=api_key, **entry)


def _keep_finished(path: Path) -> set[str]:
    """Rewrite predictions.jsonl without failed records; return the ids already done."""
    if not path.exists():
        return set()
    finished = [r for r in read_jsonl(path) if r.get("error") is None]
    with path.open("w") as f:
        for record in finished:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {r["id"] for r in finished}


async def _run_one(transport, spec, labels_path, record, prompt, semaphore) -> dict:
    async with semaphore:
        start = time.perf_counter()
        try:
            completion = await complete(transport, spec, resolve_image_path(labels_path, record), prompt)
        except FatalRequestError:
            raise
        except (RequestFailed, httpx.HTTPError, KeyError, ValueError) as error:
            logger.warning("%s failed: %s", record["id"], error)
            return {"id": record["id"], "raw": None, "error": f"{type(error).__name__}: {error}"[:500]}
        return {
            "id": record["id"],
            "raw": completion.raw,
            "input_tokens": completion.input_tokens,
            "output_tokens": completion.output_tokens,
            "ocr_pages": completion.pages,
            "latency_s": round(time.perf_counter() - start, 3),
            "cost_usd": token_cost_usd(spec, completion),
            "error": None,
        }


def _amortize_gpu_cost(path: Path, usd_per_gpu_hour: float, wall_s: float, ids: set[str]) -> None:
    """Spread this run's steady-state GPU cost (after the warm-up) evenly over the documents it produced."""
    records = read_jsonl(path)
    per_doc = usd_per_gpu_hour * wall_s / 3600 / max(len(ids), 1)
    with path.open("w") as f:
        for record in records:
            if record["id"] in ids:
                record["cost_usd"] = per_doc
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


async def run_model(
    spec: ModelSpec, labels_path: Path, out_dir: Path, concurrency: int, limit: int | None, prompt_path: Path
) -> dict:
    """Run every not-yet-finished document of the split; return the run metadata written to run.json."""
    labels = load_labels(labels_path)[:limit]
    prompt = prompt_path.read_text().strip()  # the SFT data carries the prompt without its trailing newline
    out_dir.mkdir(parents=True, exist_ok=True)
    predictions_path = out_dir / PREDICTIONS_NAME
    done = _keep_finished(predictions_path)
    todo = [r for r in labels if r["id"] not in done]
    logger.info("%s: %d documents to run, %d already done", spec.name, len(todo), len(done))
    semaphore = asyncio.Semaphore(concurrency)
    produced: set[str] = set()
    opened = time.perf_counter()
    async with open_transport(spec) as transport:
        start = time.perf_counter()
        tasks = [asyncio.create_task(_run_one(transport, spec, labels_path, r, prompt, semaphore)) for r in todo]
        with predictions_path.open("a") as f:
            try:
                for finished in asyncio.as_completed(tasks):
                    record = await finished
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    f.flush()
                    if record["error"] is None:
                        produced.add(record["id"])
            finally:
                for task in tasks:
                    task.cancel()
    wall_s = time.perf_counter() - start
    startup_s = start - opened
    if spec.usd_per_gpu_hour is not None:
        _amortize_gpu_cost(predictions_path, spec.usd_per_gpu_hour, wall_s, produced)
    records = read_jsonl(predictions_path)
    meta = {
        "model": spec.name,
        "spec": {k: v for k, v in vars(spec).items() if k != "api_key"},
        "labels": str(labels_path),
        "labels_sha256": file_sha256(labels_path),
        "prompt": prompt_path.name,
        "prompt_sha256": file_sha256(prompt_path),
        "concurrency": concurrency,
        "limit": limit,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "last_startup_s": round(startup_s, 1),
        "last_wall_s": round(wall_s, 1),
        # GPU time of the cold start, billed but kept out of the per-document cost.
        "last_startup_usd": round(spec.usd_per_gpu_hour * startup_s / 3600, 4) if spec.usd_per_gpu_hour else None,
        "n_ok": sum(r.get("error") is None for r in records),
        "n_failed": sum(r.get("error") is not None for r in records),
        "cost_usd_total": round(sum(r.get("cost_usd") or 0 for r in records), 4),
    }
    (out_dir / RUN_METADATA_NAME).write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def add_model_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", required=True, help="an entry of invoice_vlm/inference/models.json")
    parser.add_argument("--base-url", help="override the entry's base URL (e.g. a vLLM server's .../v1)")
    parser.add_argument("--model-id", help="override the model id sent to the endpoint")
    parser.add_argument("--api-key-env", help="override the variable that holds the API key")
    parser.add_argument("--adapter", help="modal_vllm: LoRA directory on the halo-runs Volume, served beside the base")
    parser.add_argument(
        "--no-persist",
        action="store_true",
        default=None,
        help="private documents (modal_vllm only): a read-only Volume and no request logs on the server; "
        "predictions stay in --out",
    )
    parser.add_argument("--max-pixels", type=int, help="modal_vllm: image pixel budget, overriding the entry's")
    parser.add_argument("--max-model-len", type=int, help="modal_vllm: vLLM context length")
    parser.add_argument("--gpu", help="modal_vllm: Modal GPU type (e.g. H200); set --usd-per-gpu-hour to its price")
    parser.add_argument(
        "--guided-schema", type=Path, help="JSON Schema to constrain decoding to (servers with structured outputs)"
    )
    parser.add_argument("--usd-per-gpu-hour", type=float, help="self-hosted price, amortized over the run")
    parser.add_argument("--seed", type=int, help="sampling seed sent with every request")
    parser.add_argument("--env-file", type=Path, help="KEY=VALUE file with API keys, read on top of the environment")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    parser.add_argument("--limit", type=int, help="only the first N documents of the split")
    parser.add_argument(
        "--prompt",
        type=Path,
        help="prompt file (default prompt_v2.txt); required with --adapter: the prompt the adapter was trained on",
    )


def resolve_prompt_path(args: argparse.Namespace) -> Path:
    """The prompt to send; raises ValueError for an adapter with no --prompt, so no run mixes prompts silently."""
    if args.prompt is not None:
        return args.prompt
    if args.adapter is not None:
        raise ValueError("--adapter needs --prompt: a trained model is evaluated with the prompt it was trained on")
    return DEFAULT_PROMPT_PATH


def spec_from_arguments(args: argparse.Namespace) -> ModelSpec:
    env = {**os.environ, **(read_env_file(args.env_file) if args.env_file else {})}
    overrides = {
        "base_url": args.base_url,
        "model": args.model_id,
        "api_key_env": args.api_key_env,
        "usd_per_gpu_hour": args.usd_per_gpu_hour,
        "adapter": args.adapter,
        "no_persist": args.no_persist,
        "max_pixels": args.max_pixels,
        "max_model_len": args.max_model_len,
        "gpu": args.gpu,
        "guided_schema": str(args.guided_schema) if args.guided_schema else None,
        "seed": args.seed,
    }
    return resolve_model_spec(args.model, overrides, env)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_model_arguments(parser)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    meta = asyncio.run(
        run_model(
            spec_from_arguments(args), args.labels, args.out, args.concurrency, args.limit, resolve_prompt_path(args)
        )
    )
    logger.info(
        "%d ok, %d failed, %.4f USD; outputs in %s", meta["n_ok"], meta["n_failed"], meta["cost_usd_total"], args.out
    )


if __name__ == "__main__":
    main()
