"""Merge a LoRA adapter on the halo-runs Volume into its base with Halo's merge script, on a CPU container.

modal run -m invoice_vlm.modal_merge --adapter-dir /mnt/halo/checkpoints/<run>/checkpoint-N --output-dir <dir>
"""

import subprocess
import time
from pathlib import Path

import modal

from invoice_vlm.modal_sft import _image, volume

app = modal.App("invoice-vlm-merge")


@app.function(image=_image("hopper"), cpu=8, memory=65536, volumes={"/mnt/halo": volume}, timeout=2 * 3600)
def merge(adapter_dir: str, output_dir: str) -> dict:
    Path("/mnt/halo/tmp").mkdir(parents=True, exist_ok=True)
    cmd = [
        "python",
        "scripts/after_training/merge_peft_adapters.py",
        "--adapter_dir",
        adapter_dir,
        "--output_dir",
        output_dir,
    ]
    start = time.time()
    proc = subprocess.run(cmd, cwd="/workspace", check=False)
    volume.commit()
    files = sorted(p.name for p in Path(output_dir).iterdir()) if Path(output_dir).is_dir() else []
    return {"returncode": proc.returncode, "seconds": round(time.time() - start), "files": files}


@app.local_entrypoint()
def main(adapter_dir: str, output_dir: str) -> None:
    result = merge.remote(adapter_dir, output_dir)
    print(result)
    if result["returncode"] != 0:
        raise SystemExit(result["returncode"])
