"""Submit a Halo SFT run to the deployed `invoice-vlm-sft` app and return at once.

A spawned call on a deployed app runs on Modal's side alone: no local client stays attached, so a dying
shell cannot cancel the run the way it cancels `modal run --detach`.

    python -m invoice_vlm.modal_submit --config sft-v3.yaml --gpu H200 --overrides "--output_dir=..."
"""

import argparse
import subprocess
from pathlib import Path

import modal

APP_NAME = "invoice-vlm-sft"
FUNCTIONS = {"H200": "train_h200", "B200": "train_b200"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="file name under competition/experiments/configs")
    parser.add_argument("--gpu", choices=FUNCTIONS, default="H200")
    parser.add_argument("--nproc", type=int, default=1)
    parser.add_argument("--overrides", default="", help="space-separated Halo --key=value overrides")
    args = parser.parse_args()
    # Deploying bakes the current configs directory into the app image.
    subprocess.run(["modal", "deploy", str(Path(__file__).with_name("modal_sft.py"))], check=True)
    fn = modal.Function.from_name(APP_NAME, FUNCTIONS[args.gpu])
    if args.nproc > 1:
        fn = fn.with_options(gpu=f"{args.gpu}:{args.nproc}", cpu=8 * args.nproc, memory=128 * 1024 * args.nproc)
    call = fn.spawn(args.config, args.nproc, args.overrides)
    print(f"function_call_id={call.object_id}")


if __name__ == "__main__":
    main()
