"""Run a Halo SFT config from competition/experiments/configs on one Modal node, on Halo's 1.3.1 image."""

import subprocess
import time
from pathlib import Path

import modal

HALO_TAG = "1.3.1"
CONFIG_DIR = Path(__file__).resolve().parents[1] / "competition" / "experiments" / "configs"
IMAGES = {"hopper": f"public.ecr.aws/whitecircle/halo:hopper-{HALO_TAG}", "blackwell": f"public.ecr.aws/whitecircle/halo:blackwell-{HALO_TAG}"}

app = modal.App("invoice-vlm-sft")
volume = modal.Volume.from_name("halo-runs", create_if_missing=True, version=2)


def _image(arch: str) -> modal.Image:
    return (
        modal.Image.from_registry(IMAGES[arch])
        .entrypoint([])
        .env(
            {
                "PYTHONPATH": "/workspace",
                "CUDA_DEVICE_MAX_CONNECTIONS": "1",
                "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
                "HF_HOME": "/mnt/halo/hf",
                "HF_DATASETS_CACHE": "/mnt/halo/hf/datasets",
                "TMPDIR": "/mnt/halo/tmp",
                "HALO_DATA_ROOT": "/mnt/halo",
            }
        )
        .add_local_dir(CONFIG_DIR, "/configs")
    )


def _train(config: str, nproc: int, overrides: str) -> dict:
    for sub in ("hf/datasets", "tmp", "checkpoints", "logs"):
        Path("/mnt/halo", sub).mkdir(parents=True, exist_ok=True)
    log = Path("/mnt/halo/logs") / f"{Path(config).stem}-{int(time.time())}.log"
    launcher = ["python"] if nproc == 1 else ["torchrun", f"--nproc_per_node={nproc}"]
    cmd = [*launcher, "scripts/training/sft.py", f"/configs/{config}", *overrides.split()]
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], capture_output=True, text=True).stdout
    start = time.time()
    with log.open("w") as f, subprocess.Popen(cmd, cwd="/workspace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        for line in proc.stdout:
            print(line, end="")
            f.write(line)
    volume.commit()
    return {"returncode": proc.returncode, "seconds": round(time.time() - start), "gpu": gpu.strip(), "log": str(log)}


@app.function(image=_image("hopper"), gpu="H200", cpu=8, volumes={"/mnt/halo": volume}, timeout=12 * 3600)
def train_h200(config: str, nproc: int, overrides: str) -> dict:
    return _train(config, nproc, overrides)


@app.function(image=_image("blackwell"), gpu="B200", cpu=8, volumes={"/mnt/halo": volume}, timeout=12 * 3600)
def train_b200(config: str, nproc: int, overrides: str) -> dict:
    return _train(config, nproc, overrides)


@app.local_entrypoint()
def main(config: str, gpu: str = "H200", nproc: int = 1, overrides: str = "") -> None:
    """`overrides` is a space-separated list of Halo `--key=value` CLI overrides."""
    fn = {"H200": train_h200, "B200": train_b200}[gpu]
    result = fn.remote(config, nproc, overrides)
    print(result)
    if result["returncode"] != 0:
        raise SystemExit(result["returncode"])
