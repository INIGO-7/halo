"""The public demo's backend: one image in, the final 35B-A3B checkpoint's JSON out.

The Space is a static page, so no secret can live in it: a CPU gateway caps the requests per UTC day before
anything reaches the GPU, and only the Space's origin passes CORS. The GPU server is the eval's vLLM command on
the merged checkpoint, scales to zero after five idle minutes, and keeps nothing: images live only inside the
request, vLLM request logging stays off, and the gateway logs no payload.

    modal deploy invoice_vlm/serving/modal_demo.py
"""

from __future__ import annotations  # FastAPI resolves its annotations inside the image, where fastapi is installed

import asyncio
import base64
import datetime
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import modal

from invoice_vlm.serving.modal_vllm import VLLM_PORT, VOLUME_MOUNT, _post, _serve_command, image, volume

CHECKPOINT = f"{VOLUME_MOUNT}/checkpoints/sft-final-35b-002/checkpoint-1000"
MAX_PIXELS = 3211264  # the budget the checkpoint trained at
MAX_MODEL_LEN = 16384
MAX_OUTPUT_TOKENS = 4096
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IDLE_SCALEDOWN_S = 300
STARTUP_TIMEOUT_S = 1200
PROMPT_PATH = "/root/prompt_v4.txt"
DAILY_REQUEST_CAP = 15  # bounds the GPU time anyone can start in a day to ~15 x the 5-minute idle window
SPACE_ORIGINS = ["https://inigogglltn-00-invoices-es-halo.static.hf.space", "https://huggingface.co"]
usage = modal.Dict.from_name("invoices-es-demo-usage", create_if_missing=True)

gateway_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("fastapi[standard]")
    .add_local_file(Path(__file__).resolve().parents[1] / "prompt_v4.txt", PROMPT_PATH)
    .add_local_python_source("invoice_vlm")
)
app = modal.App("invoices-es-demo")

with gateway_image.imports():
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.middleware.cors import CORSMiddleware


@app.cls(
    image=image,
    gpu="H200",
    volumes={VOLUME_MOUNT: volume.read_only()},
    env={"HF_HUB_OFFLINE": "1"},
    timeout=1800,
    scaledown_window=IDLE_SCALEDOWN_S,
    min_containers=0,
    max_containers=1,
)
@modal.concurrent(max_inputs=8)
class DemoServer:
    """vLLM on the merged final checkpoint; answers chat payloads the gateway builds."""

    @modal.enter()
    def start(self) -> None:
        self.process = subprocess.Popen(_serve_command(CHECKPOINT, "", MAX_MODEL_LEN, MAX_PIXELS))
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"vllm serve exited with code {self.process.returncode} during startup")
            try:
                with urllib.request.urlopen(f"http://localhost:{VLLM_PORT}/health", timeout=5) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(5)
        raise TimeoutError(f"vllm serve did not answer /health within {STARTUP_TIMEOUT_S}s")

    @modal.method()
    async def chat(self, payload: dict) -> dict:
        """The model's raw answer and token usage; raises RuntimeError when vLLM answers an error."""
        status, _, answer = await asyncio.to_thread(
            _post, f"http://localhost:{VLLM_PORT}/v1/chat/completions", payload
        )
        if status != 200:
            raise RuntimeError(f"vLLM answered HTTP {status}")
        return {"text": answer["choices"][0]["message"]["content"], "usage": answer.get("usage", {})}

    @modal.exit()
    def stop(self) -> None:
        self.process.terminate()
        self.process.wait(timeout=60)


def _image_data_uri(body: dict) -> str:
    """The request's image as a data URI; raises ValueError on anything but a base64 JPEG/PNG/WebP under the cap."""
    media_type = body.get("media_type")
    if media_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ValueError("media_type must be image/jpeg, image/png or image/webp")
    encoded = body.get("image_b64")
    if not isinstance(encoded, str) or len(encoded) * 3 // 4 > MAX_IMAGE_BYTES:
        raise ValueError(f"image_b64 must be a base64 string of at most {MAX_IMAGE_BYTES} bytes")
    base64.b64decode(encoded, validate=True)
    return f"data:{media_type};base64,{encoded}"


def _chat_payload(uri: str) -> dict:
    return {
        "model": CHECKPOINT,
        # Image before prompt: the order the SFT data trains on.
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": uri}},
            {"type": "text", "text": Path(PROMPT_PATH).read_text().strip()},
        ]}],
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "chat_template_kwargs": {"enable_thinking": False},
    }  # fmt: skip


def _take_daily_slot() -> bool:
    """Count one request against today's cap; False once the cap is spent. One gateway container, so no race."""
    day = datetime.datetime.now(datetime.UTC).date().isoformat()
    used = usage.get(day, 0)
    if used >= DAILY_REQUEST_CAP:
        return False
    usage[day] = used + 1
    return True


@app.function(image=gateway_image, timeout=120, max_containers=1)
@modal.concurrent(max_inputs=32)
@modal.asgi_app()
def gateway() -> FastAPI:
    """POST /extract {"image_b64", "media_type"} -> {"call_id"}; GET /result/{call_id} -> 202 while the model
    runs, then {"text", "usage"}. The browser polls, so a cold start never meets an HTTP timeout."""
    web = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    web.add_middleware(CORSMiddleware, allow_origins=SPACE_ORIGINS, allow_methods=["GET", "POST"],
                       allow_headers=["content-type"])  # fmt: skip

    @web.post("/extract")
    async def extract(request: Request) -> dict:
        try:
            uri = _image_data_uri(await request.json())
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if not _take_daily_slot():
            raise HTTPException(status_code=429, detail="the demo's daily request limit is spent; try tomorrow")
        call = await DemoServer().chat.spawn.aio(_chat_payload(uri))
        return {"call_id": call.object_id}

    @web.get("/result/{call_id}")
    async def result(call_id: str):
        if not call_id.startswith("fc-"):
            raise HTTPException(status_code=400, detail="not a call id")
        try:
            return await modal.FunctionCall.from_id(call_id).get.aio(timeout=0)
        except TimeoutError:
            raise HTTPException(status_code=202, detail="running") from None
        except Exception as error:
            raise HTTPException(status_code=502, detail=type(error).__name__) from error

    return web
