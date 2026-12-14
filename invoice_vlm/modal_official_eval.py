"""Runs competition/eval/run.sh, the official eval command, on Halo's public vLLM image on one Modal H200.

modal run -m invoice_vlm.modal_official_eval --model <hub id or /mnt/halo path> --seeds 0,1,2 --name <run>
The seeds run one after another in the same container; the eval set is read from the halo-runs Volume.
Writes <run>-seed<S>/ beside the caller with metrics.json, per_doc.jsonl and predictions.jsonl.
"""

import json
import subprocess
from pathlib import Path

import modal

from invoice_vlm.serving.modal_vllm import VLLM_IMAGE, VOLUME_MOUNT, volume

DATASET = f"{VOLUME_MOUNT}/eval-sets/official/fresh_eval"
REPO = "/repo"
LOCAL_REPO = Path(__file__).resolve().parents[1]

image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    .env({"HF_HOME": f"{VOLUME_MOUNT}/hf", "EVAL_OUT": "/tmp/invoice-eval"})
    .add_local_dir(LOCAL_REPO / "invoice_vlm", f"{REPO}/invoice_vlm", ignore=["**/__pycache__", "**/*.pyc"])
    .add_local_dir(LOCAL_REPO / "competition/eval", f"{REPO}/competition/eval", ignore=["data"])
)
app = modal.App("invoice-vlm-official-eval")


@app.function(image=image, gpu="H200", volumes={VOLUME_MOUNT: volume}, timeout=3 * 3600)
def evaluate(model: str, seeds: list[int]) -> list[dict]:
    runs = []
    for seed in seeds:
        subprocess.run(["bash", f"{REPO}/competition/eval/run.sh", model, str(seed), DATASET], check=True)
        out = Path("/tmp/invoice-eval") / f"{Path(model).name}-seed{seed}"
        files = {
            name: (out / name).read_text() for name in ("predictions.jsonl", "eval/metrics.json", "eval/per_doc.jsonl")
        }
        runs.append({"seed": seed, "files": files})
    return runs


@app.local_entrypoint()
def main(model: str, name: str, seeds: str = "0,1,2") -> None:
    for run in evaluate.remote(model, [int(s) for s in seeds.split(",")]):
        out = Path(f"{name}-seed{run['seed']}")
        for relative, text in run["files"].items():
            (out / relative).parent.mkdir(parents=True, exist_ok=True)
            (out / relative).write_text(text)
        print(out, json.loads(run["files"]["eval/metrics.json"])["headline"]["metrics"]["doc_exact"])  # noqa: T201
