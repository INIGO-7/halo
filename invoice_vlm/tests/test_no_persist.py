"""Where private documents may go. `--no-persist` sends them to a server that writes nothing to the Volume
and logs no request content, and no backend that cannot promise that accepts it. No model id in a mode that
trains on its requests (contributor) is accepted."""

import argparse
import asyncio
from contextlib import asynccontextmanager, nullcontext

import pytest

from invoice_vlm.inference import backends
from invoice_vlm.inference.runner import add_model_arguments, spec_from_arguments
from invoice_vlm.serving import modal_vllm


def _spec(*argv):
    parser = argparse.ArgumentParser()
    add_model_arguments(parser)
    return spec_from_arguments(parser.parse_args(argv))


def test_the_flag_reaches_the_spec_and_only_modal_vllm_accepts_it():
    assert _spec("--model", "qwen3.5-9b-modal", "--no-persist").no_persist
    assert not _spec("--model", "qwen3.5-9b-modal").no_persist
    with pytest.raises(ValueError, match="--no-persist needs a modal_vllm model"):
        _spec("--model", "openai-compatible", "--base-url", "http://x/v1", "--model-id", "m", "--no-persist")


class _FakeServer:
    def __init__(self, kind, built, gpu=None):
        self.kind, self.built, self.gpu = kind, built, gpu

    def with_options(self, gpu):
        return _FakeServer(self.kind, self.built, gpu)

    def __call__(self, **params):
        self.built.append((self.kind, self.gpu, params))
        return object()


def _open_server(monkeypatch, *argv):
    """The (server class, GPU option, parameters) open_transport builds for these runner arguments."""
    built = []

    @asynccontextmanager
    async def app_run():
        yield

    async def warm(self, model):
        return None

    monkeypatch.setattr(backends, "VllmServer", _FakeServer("shared", built))
    monkeypatch.setattr(backends, "PrivateVllmServer", _FakeServer("private", built))
    monkeypatch.setattr(backends.app, "run", app_run)
    monkeypatch.setattr(backends.modal, "enable_output", nullcontext)
    monkeypatch.setattr(backends.ModalVllmTransport, "warm", warm)
    spec = _spec("--model", "qwen3.5-9b-modal", *argv)

    async def open_once():
        async with backends.open_transport(spec):
            pass

    asyncio.run(open_once())
    return built


@pytest.mark.parametrize(("argv", "expected"), [(["--no-persist"], "private"), ([], "shared")])
def test_no_persist_runs_on_the_private_server(monkeypatch, argv, expected):
    assert [kind for kind, _, _ in _open_server(monkeypatch, *argv)] == [expected]


def test_resolution_context_and_gpu_reach_the_server(monkeypatch):
    argv = ["--no-persist", "--max-pixels", "3211264", "--max-model-len", "24576", "--gpu", "H200"]
    [(kind, gpu, params)] = _open_server(monkeypatch, *argv)
    assert (kind, gpu, params["max_pixels"], params["max_model_len"]) == ("private", "H200", 3211264, 24576)
    [(_, gpu, params)] = _open_server(monkeypatch)
    assert gpu is None and "max_model_len" not in params and params["max_pixels"] == 1003520
    with pytest.raises(ValueError, match="apply to a modal_vllm model"):
        _spec("--model", "openai-compatible", "--base-url", "http://x/v1", "--model-id", "m", "--gpu", "H200")


class _Process:
    def poll(self):
        return None


class _Health:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize(("server", "commits"), [(modal_vllm.VllmServer, 1), (modal_vllm.PrivateVllmServer, 0)])
def test_only_the_shared_server_commits_the_volume(monkeypatch, server, commits):
    commands, committed = [], []
    monkeypatch.setattr(modal_vllm.subprocess, "Popen", lambda command: commands.append(command) or _Process())
    monkeypatch.setattr(modal_vllm.urllib.request, "urlopen", lambda url, timeout: _Health())
    monkeypatch.setattr(modal_vllm.volume, "commit", lambda: committed.append(1))
    instance = server._get_user_cls()()
    instance.model, instance.adapter, instance.max_model_len, instance.max_pixels = "base", "", 1024, 0
    instance.start()
    assert len(committed) == commits
    assert "--no-enable-log-requests" in commands[0]


def test_a_contributor_mode_model_id_is_refused():
    # Contributor mode hands the requests over for training; documents never go to it.
    with pytest.raises(ValueError, match="contributor mode"):
        _spec("--model", "muse-spark-1.3", "--model-id", "muse-spark-1.3-contributor", "--api-key-env", "PATH")
    assert _spec("--model", "muse-spark-1.3", "--api-key-env", "PATH").model == "muse-spark-1.3"
