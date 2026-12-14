"""Reading labels.jsonl and predictions.jsonl, the two inputs of the evaluation."""

import hashlib
import json
from pathlib import Path

PREDICTIONS_NAME = "predictions.jsonl"
RUN_METADATA_NAME = "run.json"


def read_jsonl(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_labels(path: Path) -> list[dict]:
    """Labels in file order; raises on a duplicate id or a record without `id`, `image` and `label`."""
    labels = read_jsonl(path)
    seen: set[str] = set()
    for record in labels:
        missing = {"id", "image", "label"} - set(record)
        if missing:
            raise ValueError(f"{path}: record {record.get('id')!r} lacks {sorted(missing)}")
        if record["id"] in seen:
            raise ValueError(f"{path}: duplicate id {record['id']!r}")
        seen.add(record["id"])
    return labels


def label_metadata(record: dict) -> dict:
    """A label's `channel`, `template_family`, `regime`...: under `metadata` when present, else top-level."""
    return record.get("metadata") or record


def resolve_image_path(labels_path: Path, record: dict) -> Path:
    """A label's `image` is absolute or relative to the directory of its labels.jsonl."""
    image = Path(record["image"])
    return image if image.is_absolute() else labels_path.parent / image


def load_predictions(path: Path, label_ids: set[str]) -> dict[str, dict]:
    """Predictions keyed by id; raises on a duplicate id or an id the labels do not hold."""
    predictions: dict[str, dict] = {}
    for record in read_jsonl(path):
        if record["id"] in predictions:
            raise ValueError(f"{path}: duplicate prediction for {record['id']!r}")
        predictions[record["id"]] = record
    extra = set(predictions) - label_ids
    if extra:
        raise ValueError(f"{path}: {len(extra)} predictions for ids not in the labels, e.g. {sorted(extra)[:3]}")
    return predictions
