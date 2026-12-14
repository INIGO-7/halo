"""General-capability check of a model with lm-eval's vLLM backend on Halo's vLLM image, one Modal H200.

modal run -m invoice_vlm.modal_general_eval --model <hub id or /mnt/halo path> --name <run> [--smoke]
Chat template on, thinking off, greedy: IFEval (300 prompts), GSM8K test (300), MMLU (9 per subject, 513).
Writes <run>.json beside the caller: per-task aggregates plus each item's score, for paired comparisons.
"""

import json
import subprocess
from pathlib import Path

import modal

from invoice_vlm.serving.modal_vllm import VLLM_IMAGE, VOLUME_MOUNT, volume

# (tasks, --limit): --limit applies to each task, so MMLU's 57 subjects take 9 items each.
PASSES = (("ifeval,gsm8k", 300), ("mmlu", 9))
SCORES = {"ifeval": "prompt_level_strict_acc", "gsm8k": "exact_match", "mmlu": "acc"}
# GSM8K logs each item once per answer filter; the flexible one reads the last number of a chat answer.
FILTERS = {"gsm8k": "flexible-extract"}

image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    # Pin every package the image already ships, so lm-eval adds its own dependencies without moving vLLM's.
    .run_commands(
        "pip freeze | grep -v '@' > /tmp/constraints.txt",
        "pip install -c /tmp/constraints.txt 'lm-eval[ifeval]' langdetect immutabledict",
        "python -c \"import nltk; nltk.download('punkt'); nltk.download('punkt_tab')\"",
    )
    .env({"HF_HOME": f"{VOLUME_MOUNT}/hf", "HF_DATASETS_TRUST_REMOTE_CODE": "1"})
)
app = modal.App("invoice-vlm-general-eval")


def _item_scores(out_dir: Path) -> dict[str, dict[str, float]]:
    """task family -> {"<subtask>/<doc_id>": score} from lm-eval's per-sample logs."""
    items: dict[str, dict[str, float]] = {}
    for path in out_dir.rglob("samples_*.jsonl"):
        subtask = path.stem.removeprefix("samples_").rsplit("_", 1)[0]
        family = next(f for f in SCORES if subtask.startswith(f))
        for line in path.read_text().splitlines():
            sample = json.loads(line)
            if family in FILTERS and sample["filter"] != FILTERS[family]:
                continue
            items.setdefault(family, {})[f"{subtask}/{sample['doc_id']}"] = float(sample[SCORES[family]])
    return items


@app.function(image=image, gpu="H200", volumes={VOLUME_MOUNT: volume}, timeout=3 * 3600)
def evaluate(model: str, smoke: bool) -> dict:
    model_args = (
        f"pretrained={model},dtype=bfloat16,max_model_len=8192,gpu_memory_utilization=0.88,enable_thinking=False"
    )
    aggregates, items = {}, {}
    for tasks, limit in PASSES:
        out_dir = Path("/tmp/lm-eval") / tasks.replace(",", "-")
        cmd = [
            "lm_eval", "--model", "vllm", "--model_args", model_args, "--tasks", tasks,
            "--apply_chat_template", "--fewshot_as_multiturn", "--gen_kwargs", "temperature=0",
            "--batch_size", "auto", "--seed", "0", "--limit", str(2 if smoke else limit),
            "--log_samples", "--output_path", str(out_dir),
        ]  # fmt: skip
        subprocess.run(cmd, check=True)
        for path in out_dir.rglob("results_*.json"):
            aggregates.update(json.loads(path.read_text())["results"])
        items.update(_item_scores(out_dir))
    return {"model": model, "aggregates": aggregates, "items": items}


@app.local_entrypoint()
def main(model: str, name: str, smoke: bool = False) -> None:
    result = evaluate.remote(model, smoke)
    Path(f"{name}.json").write_text(json.dumps(result, indent=1) + "\n")
    print({family: len(scores) for family, scores in result["items"].items()})  # noqa: T201
