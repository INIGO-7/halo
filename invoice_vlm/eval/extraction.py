"""The rule that turns a model's raw text into a JSON object, the same for every model.

Candidates are tried in a fixed order and the first that `json.loads` to an object wins. No repair is
attempted (no trailing-comma fixes, no quote rewriting): a model that cannot emit JSON is scored as such.
"""

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import jsonschema

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCED_BLOCK = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n?(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class Extraction:
    """The parsed object (or None), the rule that produced it, and whether it meets the contract's schema."""

    obj: dict | None
    rule: str | None
    schema_valid: bool


def _candidates(text: str):
    yield "raw", text
    for match in _FENCED_BLOCK.finditer(text):
        yield "fence", match.group(1).strip()
    first, last = text.find("{"), text.rfind("}")
    if first != -1 and last > first:
        yield "braces", text[first : last + 1]


@cache
def _validator(schema_path: Path) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(json.loads(schema_path.read_text()))


def extract_json(raw: str | None, schema_path: Path) -> Extraction:
    """Extract the JSON object from raw model text.

    Order: drop closed `<think>...</think>` blocks and surrounding whitespace; then try (1) the whole text,
    (2) each fenced code block (```json or a bare ```) in order, (3) the span from the first `{` to the
    last `}`. The first candidate that parses to a JSON object is the extraction; nothing else is tried.
    Validity is checked against `schema_path`, the schema of the labels' contract.
    """
    if not raw:
        return Extraction(None, None, False)
    text = _THINK_BLOCK.sub("", raw).strip()
    for rule, candidate in _candidates(text):
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return Extraction(obj, rule, _validator(schema_path).is_valid(obj))
    return Extraction(None, None, False)
