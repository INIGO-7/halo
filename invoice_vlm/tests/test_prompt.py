"""The prompt a run sends: v2 names every key of schema v1, and an adapter is evaluated with its training prompt."""

import argparse
import json
import re
from pathlib import Path

import pytest

from invoice_vlm.inference.runner import DEFAULT_PROMPT_PATH, add_model_arguments, resolve_prompt_path

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schema_v1.json").read_text())


def _schema_keys(node: dict) -> set[str]:
    keys = set(node.get("properties", {}))
    for child in node.get("properties", {}).values():
        keys |= _schema_keys(child.get("items", child))
    return keys


def test_default_prompt_names_every_schema_key():
    words = set(re.findall(r"[a-z_]+", DEFAULT_PROMPT_PATH.read_text()))
    assert _schema_keys(SCHEMA) - words == set()


def test_default_prompt_never_asks_for_a_null_object():
    # The schema requires supplier, customer and withholding as objects; prompt_v1's
    # "customer {name, tax_id} (null si no aparece)" made models answer "customer": null.
    text = DEFAULT_PROMPT_PATH.read_text()
    assert "(null si no aparece)" not in text
    assert '"customer": {"name": null, "tax_id": null}' in text


def test_an_adapter_needs_its_training_prompt():
    parser = argparse.ArgumentParser()
    add_model_arguments(parser)
    base = parser.parse_args(["--model", "m"])
    assert resolve_prompt_path(base) == DEFAULT_PROMPT_PATH
    with pytest.raises(ValueError, match="--prompt"):
        resolve_prompt_path(parser.parse_args(["--model", "m", "--adapter", "runs/sft"]))
    trained = parser.parse_args(["--model", "m", "--adapter", "runs/sft", "--prompt", "prompt_v1.txt"])
    assert resolve_prompt_path(trained) == Path("prompt_v1.txt")
