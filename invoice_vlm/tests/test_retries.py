"""The runner's retry rule: transient statuses are retried, per-document failures recorded, fatal ones stop."""

import asyncio
import json
from pathlib import Path

import pytest

from invoice_vlm.eval.contracts import CONTRACTS
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.inference import backends
from invoice_vlm.inference.backends import FatalRequestError, RequestFailed, _post_json


class _Scripted:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    async def send(self, path, payload):
        self.calls += 1
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def instant(delay):
        return None

    monkeypatch.setattr(backends.asyncio, "sleep", instant)


def test_transient_statuses_are_retried_until_success():
    transport = _Scripted((429, {"Retry-After": "1"}, "slow down"), (503, {}, "busy"), (200, {}, {"ok": 1}))
    assert asyncio.run(_post_json(transport, "/chat/completions", {})) == {"ok": 1}
    assert transport.calls == 3


def test_retries_are_bounded():
    transport = _Scripted(*[(500, {}, "boom")] * backends.MAX_ATTEMPTS)
    with pytest.raises(RequestFailed):
        asyncio.run(_post_json(transport, "/chat/completions", {}))
    assert transport.calls == backends.MAX_ATTEMPTS


def test_client_errors_fail_the_document_or_the_run():
    with pytest.raises(RequestFailed):
        asyncio.run(_post_json(_Scripted((400, {}, "bad image")), "/chat/completions", {}))
    with pytest.raises(FatalRequestError):
        asyncio.run(_post_json(_Scripted((401, {}, "bad key")), "/chat/completions", {}))


def test_chunked_reasoning_content_becomes_text_the_extraction_reads():
    # The shape mistral-large-4-0 returns: a thinking chunk (itself a chunk list), then the answer.
    content = [
        {"type": "thinking", "thinking": [{"type": "text", "text": 'Borrador: {"total": "1.00"}'}]},
        {"type": "text", "text": '```json\n{"total": "9.99"}\n```'},
    ]
    raw = backends.message_text(content)
    assert raw.startswith("<think>Borrador")
    assert extract_json(raw, CONTRACTS["1"].schema_path).obj == {"total": "9.99"}
    assert backends.message_text("plain") == "plain"
    assert backends.message_text(None) == ""
    with pytest.raises(ValueError, match="image_url"):
        backends.message_text([{"type": "image_url"}])


def test_a_guided_schema_constrains_the_request(tmp_path):
    # vLLM silently drops a constraint holding if/then/else, so the top-level conditionals are not sent.
    schema = {"type": "object", "properties": {"total": {"type": "string"}}}
    conditional = {"allOf": [{"if": {"properties": {"total": {"const": "0"}}}, "then": {"required": ["total"]}}]}
    (tmp_path / "s.json").write_text(json.dumps({**schema, **conditional}))
    sent = []

    class _Capture:
        async def send(self, path, payload):
            sent.append(payload)
            return 200, {}, {"choices": [{"message": {"content": "{}"}}], "usage": {}}

    spec = backends.ModelSpec(name="m", backend="chat", base_url="http://x", model="m")
    asyncio.run(backends._chat(_Capture(), spec, []))
    assert "response_format" not in sent[0]
    spec.guided_schema = str(tmp_path / "s.json")
    asyncio.run(backends._chat(_Capture(), spec, []))
    assert sent[1]["response_format"] == {"type": "json_schema", "json_schema": {"name": "invoice", "schema": schema}}


def test_a_conditional_vllm_cannot_enforce_is_refused(tmp_path):
    nested = {"type": "object", "properties": {"a": {"if": {"const": 1}, "then": {"type": "integer"}}}}
    (tmp_path / "s.json").write_text(json.dumps(nested))
    with pytest.raises(ValueError, match="cannot enforce"):
        backends.guided_schema(tmp_path / "s.json")
    full = backends.guided_schema(Path(__file__).resolve().parents[1] / "schema_v2.json")
    assert "allOf" not in full and full["properties"]["total"]
