"""Model backends: an OpenAI-compatible chat endpoint (Mistral, vLLM, Nebius, Gemini's compatibility
endpoint), Mistral OCR followed by a chat model, and vLLM on a Modal GPU. Each turns one image plus the
prompt into raw text."""

import asyncio
import base64
import json
import logging
import random
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import modal

from invoice_vlm.serving.modal_vllm import ADAPTER_NAME, PrivateVllmServer, VllmServer, app

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 6
MAX_BACKOFF_S = 60.0
# Default output budget; a reasoning model sets its own `max_output_tokens`, its thinking counts against it.
MAX_OUTPUT_TOKENS = 4096
REQUEST_TIMEOUT_S = 180.0
_RETRY_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504}
_FATAL_STATUSES = {401, 402, 403, 404}
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
# Inserted between prompt_v1 and the OCR text, the OCR variant's stand-in for the image.
OCR_TEXT_HEADER = "\n\nTexto de la factura (OCR):\n"


class RequestFailed(RuntimeError):
    """One document's request failed for good; the run records it and goes on."""


class FatalRequestError(RuntimeError):
    """A response that every later request would repeat (bad key, no credit, unknown model): the run stops."""


@dataclass
class Completion:
    raw: str
    input_tokens: int
    output_tokens: int
    pages: int = 0


@dataclass
class ModelSpec:
    """One models.json entry, with CLI overrides applied."""

    name: str
    backend: str
    base_url: str | None
    model: str
    adapter: str | None = None
    max_pixels: int | None = None
    api_key: str | None = None
    image_format: str = "url_object"
    extra_body: dict = field(default_factory=dict)
    max_output_tokens: int = MAX_OUTPUT_TOKENS
    ocr_model: str | None = None
    usd_per_mtok_in: float | None = None
    usd_per_mtok_out: float | None = None
    usd_per_1000_pages: float | None = None
    usd_per_gpu_hour: float | None = None
    # modal_vllm only: the server's context length (None keeps its default) and a GPU other than the class's.
    max_model_len: int | None = None
    gpu: str | None = None
    # A JSON Schema file the server constrains decoding to (vLLM structured outputs); None decodes freely.
    guided_schema: str | None = None
    # modal_vllm only: serve from PrivateVllmServer, which writes nothing to the Volume or the logs.
    no_persist: bool = False
    # Sampling seed sent with each request; decoding stays greedy, so it only pins any tie the server breaks.
    seed: int | None = None


def image_data_uri(path: Path) -> str:
    mime = _MIME.get(path.suffix.lower())
    if mime is None:
        raise ValueError(f"unsupported image type {path.suffix!r} for {path}; expected one of {sorted(_MIME)}")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


class HttpTransport:
    """Sends payloads to an OpenAI-compatible base URL over HTTP."""

    def __init__(self, client: httpx.AsyncClient, base_url: str):
        self.client, self.base_url = client, base_url

    async def send(self, path: str, payload: dict) -> tuple[int, dict, object]:
        response = await self.client.post(f"{self.base_url}{path}", json=payload)
        body = response.json() if response.status_code < 400 else response.text
        return response.status_code, dict(response.headers), body


class ModalVllmTransport:
    """Sends chat payloads to the vLLM server inside a Modal container through its `chat` method."""

    def __init__(self, server):
        self.server = server

    async def warm(self, model: str) -> None:
        """Start the container and wait for vLLM, so no document's latency carries the cold start."""
        status, _, body = await self.send(
            "/chat/completions", {"model": model, "messages": [{"role": "user", "content": "ok"}], "max_tokens": 1}
        )
        if status >= 400:
            raise FatalRequestError(f"warm-up request to the Modal vLLM server failed: HTTP {status}: {body}")

    async def send(self, path: str, payload: dict) -> tuple[int, dict, object]:
        if path != "/chat/completions":
            raise ValueError(f"the Modal vLLM server answers only /chat/completions, not {path}")
        return tuple(await self.server.chat.remote.aio(payload))


async def _post_json(transport, path: str, payload: dict) -> dict:
    """Send with exponential backoff and jitter on timeouts, connection errors, 429 and 5xx.

    Honors Retry-After. Raises FatalRequestError on 401/402/403/404 (key, billing or model id wrong for every
    document), and RequestFailed on any other 4xx or once MAX_ATTEMPTS are spent.
    """
    for attempt in range(MAX_ATTEMPTS):
        try:
            status, headers, body = await transport.send(path, payload)
        except (httpx.TimeoutException, httpx.TransportError) as error:
            if attempt == MAX_ATTEMPTS - 1:
                raise
            delay = min(MAX_BACKOFF_S, 2**attempt) * (0.5 + random.random())
            logger.warning("%s on %s, retry %d in %.1fs", type(error).__name__, path, attempt + 1, delay)
        else:
            if status < 400:
                return body
            if status in _FATAL_STATUSES:
                raise FatalRequestError(f"HTTP {status} from {path}: {str(body)[:500]}")
            if status not in _RETRY_STATUSES or attempt == MAX_ATTEMPTS - 1:
                raise RequestFailed(f"HTTP {status} from {path}: {str(body)[:500]}")
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 2**attempt
            delay = min(MAX_BACKOFF_S, delay) * (0.5 + random.random())
            logger.warning("HTTP %d on %s, retry %d in %.1fs", status, path, attempt + 1, delay)
        await asyncio.sleep(delay)
    raise AssertionError("unreachable")


def _image_part(spec: ModelSpec, uri: str) -> dict:
    # Mistral documents the bare-string form; OpenAI, vLLM and the other compatible servers take an object.
    if spec.image_format == "url_string":
        return {"type": "image_url", "image_url": uri}
    return {"type": "image_url", "image_url": {"url": uri}}


def message_text(content) -> str:
    """A chat message's content as one string. A list of chunks (Mistral's reasoning models) is joined in order,
    with each thinking chunk wrapped in <think>...</think> so the eval's extraction rule drops it."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for chunk in content:
        if chunk.get("type") == "thinking":
            parts.append(f"<think>{message_text(chunk.get('thinking'))}</think>")
        elif chunk.get("type") == "text":
            parts.append(chunk.get("text") or "")
        else:
            raise ValueError(
                f"unexpected content chunk type {chunk.get('type')!r}; message_text reads text and thinking"
            )
    return "".join(parts)


def guided_schema(path: Path) -> dict:
    """The schema as vLLM's structured outputs can enforce it: without the top-level `allOf` conditionals.

    vLLM drops the whole constraint, silently, on a schema holding if/then/else; the conditionals (schema v2's
    no_factura nulls) stay with the scorer's validation. Raises ValueError for an `if` anywhere else.
    """
    schema = {k: v for k, v in json.loads(path.read_text()).items() if k != "allOf"}
    if '"if"' in json.dumps(schema):
        raise ValueError(f"{path} has an if/then/else outside its top-level allOf, which vLLM cannot enforce")
    return schema


async def _chat(transport, spec: ModelSpec, content: list[dict]) -> Completion:
    payload = {
        "model": ADAPTER_NAME if spec.adapter else spec.model,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0,
        "max_tokens": spec.max_output_tokens,
        **spec.extra_body,
    }
    if spec.seed is not None:
        payload["seed"] = spec.seed
    if spec.guided_schema:
        schema = guided_schema(Path(spec.guided_schema))
        payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "invoice", "schema": schema}}
    body = await _post_json(transport, "/chat/completions", payload)
    usage = body.get("usage") or {}
    return Completion(
        raw=message_text(body["choices"][0]["message"].get("content")),
        input_tokens=usage.get("prompt_tokens", 0),
        output_tokens=usage.get("completion_tokens", 0),
    )


async def complete(transport, spec: ModelSpec, image: Path, prompt: str) -> Completion:
    """Run one document through the spec's backend: `chat` sends image and prompt in one user turn;
    `ocr_chat` sends the image to the OCR model and then the prompt followed by the OCR markdown;
    `modal_vllm` is `chat` against the Modal vLLM server."""
    uri = image_data_uri(image)
    if spec.backend in ("chat", "modal_vllm"):
        # Image before prompt: the order the SFT data trains on.
        return await _chat(transport, spec, [_image_part(spec, uri), {"type": "text", "text": prompt}])
    if spec.backend == "ocr_chat":
        ocr = await _post_json(
            transport,
            "/ocr",
            {"model": spec.ocr_model, "document": {"type": "image_url", "image_url": uri}},
        )
        text = "\n\n".join(page.get("markdown", "") for page in ocr.get("pages", []))
        completion = await _chat(transport, spec, [{"type": "text", "text": prompt + OCR_TEXT_HEADER + text}])
        completion.pages = (ocr.get("usage_info") or {}).get("pages_processed", len(ocr.get("pages", [])))
        return completion
    raise ValueError(f"unknown backend {spec.backend!r}; expected 'chat', 'ocr_chat' or 'modal_vllm'")


@asynccontextmanager
async def open_transport(spec: ModelSpec):
    """The spec's transport, open for the duration of the block: an HTTP client, or for `modal_vllm` an
    ephemeral Modal app whose GPU container is started and warmed before the block and stops after it."""
    if spec.backend == "modal_vllm":
        with modal.enable_output():
            async with app.run():
                server_cls = PrivateVllmServer if spec.no_persist else VllmServer
                if spec.gpu:
                    server_cls = server_cls.with_options(gpu=spec.gpu)
                length = {"max_model_len": spec.max_model_len} if spec.max_model_len else {}
                server = server_cls(
                    model=spec.model, adapter=spec.adapter or "", max_pixels=spec.max_pixels or 0, **length
                )
                transport = ModalVllmTransport(server)
                await transport.warm(ADAPTER_NAME if spec.adapter else spec.model)
                yield transport
        return
    headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
    async with httpx.AsyncClient(headers=headers, timeout=REQUEST_TIMEOUT_S) as client:
        yield HttpTransport(client, spec.base_url)


def token_cost_usd(spec: ModelSpec, completion: Completion) -> float | None:
    """API cost of one document from list prices; None for a self-hosted model billed per GPU hour."""
    if spec.usd_per_mtok_in is None or spec.usd_per_mtok_out is None:
        return None
    cost = (completion.input_tokens * spec.usd_per_mtok_in + completion.output_tokens * spec.usd_per_mtok_out) / 1e6
    if spec.usd_per_1000_pages is not None:
        cost += completion.pages * spec.usd_per_1000_pages / 1000
    return cost
