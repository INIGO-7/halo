"""A vLLM server on one Modal GPU that answers OpenAI chat payloads through a Modal method, not a web endpoint.

Runs on Halo's vLLM image of the pinned release; the Hub cache lives on the `halo-runs` Volume so a second
start skips the download. Imports only the standard library and modal: this module is the container's entry.
"""

import asyncio
import json
import logging
import subprocess
import time
import urllib.error
import urllib.request

import modal

logger = logging.getLogger(__name__)

VLLM_IMAGE = "public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1"
GPU = "H100!"
VOLUME_NAME = "halo-runs"
VOLUME_MOUNT = "/mnt/halo"
VLLM_PORT = 8000
ADAPTER_NAME = "adapter"
STARTUP_TIMEOUT_S = 1800
REQUEST_TIMEOUT_S = 600
MAX_CONCURRENT_REQUESTS = 32
MAX_LORA_RANK = 64

image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    # The development routes let any caller load weights or pause the engine; this server only answers.
    .env({"VLLM_SERVER_DEV_MODE": "0", "HF_HOME": f"{VOLUME_MOUNT}/hf"})
    .add_local_python_source("invoice_vlm")
)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True, version=2)
app = modal.App("invoice-vlm-vllm")


def _post(url: str, payload: dict) -> tuple[int, dict, object]:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read().decode(errors="replace")


def _serve_command(model: str, adapter: str, max_model_len: int, max_pixels: int) -> list[str]:
    command = [
        "vllm", "serve", model,
        "--port", str(VLLM_PORT),
        "--max-model-len", str(max_model_len),
        "--limit-mm-per-prompt", json.dumps({"image": 1}),
        "--max-num-seqs", str(MAX_CONCURRENT_REQUESTS),
        # Pinned off: request logging would put document text in the container logs Modal keeps.
        "--no-enable-log-requests",
    ]  # fmt: skip
    if max_pixels:
        command += ["--mm-processor-kwargs", json.dumps({"max_pixels": max_pixels})]
    if adapter:
        command += ["--enable-lora", "--max-lora-rank", str(MAX_LORA_RANK)]
        command += ["--lora-modules", f"{ADAPTER_NAME}={adapter}"]
    return command


class _VllmServerBody:
    """The server both Modal classes run. `model` is a Hub id; `adapter`, when set, is a LoRA directory on the
    Volume served as ADAPTER_NAME. `persist_volume`: commit the Hub cache to the Volume once vLLM is up."""

    persist_volume = True
    model: str = modal.parameter()
    adapter: str = modal.parameter(default="")
    max_model_len: int = modal.parameter(default=16384)
    # The image budget the adapter trained at (the SFT config's max_pixels); 0 keeps the processor default.
    max_pixels: int = modal.parameter(default=0)

    @modal.enter()
    def start(self) -> None:
        self.process = subprocess.Popen(_serve_command(self.model, self.adapter, self.max_model_len, self.max_pixels))
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"vllm serve exited with code {self.process.returncode} during startup")
            try:
                with urllib.request.urlopen(f"http://localhost:{VLLM_PORT}/health", timeout=5) as response:
                    if response.status == 200:
                        if self.persist_volume:
                            volume.commit()
                        return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(5)
        raise TimeoutError(f"vllm serve did not answer /health within {STARTUP_TIMEOUT_S}s")

    @modal.method()
    async def chat(self, payload: dict) -> tuple[int, dict, object]:
        """Forward one /v1/chat/completions payload; returns (HTTP status, headers, JSON body or error text)."""
        return await asyncio.to_thread(_post, f"http://localhost:{VLLM_PORT}/v1/chat/completions", payload)

    @modal.exit()
    def stop(self) -> None:
        self.process.terminate()
        self.process.wait(timeout=60)


@app.cls(
    image=image,
    gpu=GPU,
    volumes={VOLUME_MOUNT: volume},
    timeout=3600,
    scaledown_window=120,
    max_containers=1,
)
@modal.concurrent(max_inputs=MAX_CONCURRENT_REQUESTS)
class VllmServer(_VllmServerBody):
    """The server for synthetic splits: the Hub cache it downloads is kept on the Volume."""


@app.cls(
    image=image,
    gpu=GPU,
    # Read-only and offline: the weights and adapter must already be on the Volume, and nothing is written back.
    volumes={VOLUME_MOUNT: volume.read_only()},
    env={"HF_HUB_OFFLINE": "1"},
    timeout=3600,
    scaledown_window=120,
    max_containers=1,
)
@modal.concurrent(max_inputs=MAX_CONCURRENT_REQUESTS)
class PrivateVllmServer(_VllmServerBody):
    """The server for private documents (`--no-persist`): images arrive only inside the request, and neither
    the Volume nor the logs receive anything from them; predictions are written by the caller, locally."""

    persist_volume = False
