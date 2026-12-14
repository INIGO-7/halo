"""Client of an OpenAI-compatible chat API for the generator's one-off catalog builds: the provider's key from its
environment variable or a ``.env`` file (never logged), a spend meter that refuses calls past a budget, and JSON
requests. Only providers whose terms let their outputs build training data belong in ``PROVIDERS`` (open-weight
models under licenses that allow it); an API whose terms forbid training on its outputs never does."""

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

ATTEMPTS = 4


@dataclass(frozen=True)
class Provider:
    base_url: str
    key_env: str
    usd_per_m_input: float  # upper bounds of the listed prices, so the meter errs on the safe side
    usd_per_m_output: float


PROVIDERS = {
    "nebius": Provider("https://api.tokenfactory.nebius.com/v1", "NEBIUS_API_KEY", 0.3, 1.0),
}


def read_key(provider: Provider, env_file: Path | None) -> str:
    """The provider's key from the environment or from ``env_file``."""
    key = os.environ.get(provider.key_env)
    if not key and env_file is not None:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{provider.key_env}="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        raise RuntimeError(f"{provider.key_env} is not set; export it or pass --env-file with the repo's .env")
    return key


class Spend:
    """Dollars spent so far in this process; ``require_budget`` raises once ``budget_usd`` is reached."""

    def __init__(self, provider: Provider, budget_usd: float) -> None:
        self.provider = provider
        self.budget_usd = budget_usd
        self.input_tokens = 0
        self.output_tokens = 0
        self.lock = threading.Lock()

    @property
    def usd(self) -> float:
        p = self.provider
        return (self.input_tokens * p.usd_per_m_input + self.output_tokens * p.usd_per_m_output) / 1e6

    def add_tokens(self, usage: dict) -> None:
        with self.lock:
            self.input_tokens += usage.get("prompt_tokens", 0)
            self.output_tokens += usage.get("completion_tokens", 0)

    def require_budget(self) -> None:
        if self.usd >= self.budget_usd:
            raise RuntimeError(f"spent {self.usd:.2f} USD, at the {self.budget_usd:.2f} USD budget; raise --budget")


def post(provider: Provider, key: str, path: str, body: dict, timeout: float = 600) -> dict:
    """The JSON answer of ``POST {base_url}{path}``, retried on network errors and 5xx/429 answers."""
    request = urllib.request.Request(
        f"{provider.base_url}{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise RuntimeError(f"{path}: HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}") from None
            logger.warning("%s: HTTP %d, attempt %d", path, exc.code, attempt + 1)
        except (urllib.error.URLError, TimeoutError) as exc:
            logger.warning("%s: %s, attempt %d", path, type(exc).__name__, attempt + 1)
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"{path}: no answer in {ATTEMPTS} attempts")
