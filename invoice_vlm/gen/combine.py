"""Combine split parquets into one file, validating every label against schema v2: shuffled for training, with
per-sample annotations (``legibility.jsonl``) merged into each row's metadata, illegible samples dropped or kept and,
with ``--prompt``, every user turn rewritten to that prompt (the labels never change).

python -m invoice_vlm.gen.combine --out v4/train_all.parquet --seed 4 v3/train/train.parquet v4/train/train.parquet
"""

import argparse
import json
import logging
from pathlib import Path

import jsonschema
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from invoice_vlm.gen.build import SCHEMA

logger = logging.getLogger(__name__)
ROWS_PER_WRITE = 1000  # rows per written batch, well under Arrow's 2 GiB offset limit for the image bytes


def _labels(table: pa.Table) -> list[dict]:
    """The assistant answer of every row, parsed."""
    return [json.loads(messages[-1]["content"][0]["text"]) for messages in table.column("messages").to_pylist()]


def load_annotations(paths: list[Path]) -> dict[str, dict]:
    """id -> the fields to merge into that row's metadata, from JSON lines carrying ``id`` and those fields."""
    annotations = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            annotations[record.pop("id")] = record
    return annotations


def _annotated(batch: pa.Table, annotations: dict[str, dict]) -> pa.Table:
    if not annotations:
        return batch
    metadata = [
        json.dumps({**json.loads(m), **annotations[i]}, ensure_ascii=False) if i in annotations else m
        for i, m in zip(batch.column("id").to_pylist(), batch.column("metadata").to_pylist(), strict=True)
    ]
    return batch.set_column(batch.schema.get_field_index("metadata"), "metadata", pa.array(metadata))


def _reprompted(batch: pa.Table, prompt: str | None) -> pa.Table:
    if prompt is None:
        return batch
    column = batch.column("messages")
    messages = [
        [
            {**m, "content": [{**part, "text": prompt} if part["type"] == "text" else part for part in m["content"]]}
            if m["role"] == "user"
            else m
            for m in conversation
        ]
        for conversation in column.to_pylist()
    ]
    return batch.set_column(batch.schema.get_field_index("messages"), "messages", pa.array(messages, column.type))


def _illegible(metadata: str) -> bool:
    return bool(json.loads(metadata).get("illegible")) if metadata else False


def combine(
    inputs: list[Path],
    out: Path,
    seed: int | None,
    annotations: dict[str, dict] | None = None,
    drop_illegible: bool = False,
    prompt: str | None = None,
) -> list[str]:
    """Concatenate ``inputs``, shuffle with ``seed`` (``None`` keeps their order), merge ``annotations`` into the
        metadata, drop the rows annotated or marked ``illegible`` with ``drop_illegible``, set every user turn's text to
    ``prompt`` when given, write ``out`` and return its ids in
        order; raises ValueError on a duplicate id or a label that schema v2 rejects, before writing anything."""
    annotations = annotations or {}
    table = pa.concat_tables([pq.read_table(path) for path in inputs])
    ids = table.column("id").to_pylist()
    if len(ids) != len(set(ids)):
        raise ValueError(f"{len(ids) - len(set(ids))} duplicate ids across {[str(p) for p in inputs]}")
    validator = jsonschema.Draft202012Validator(SCHEMA)
    invalid = [i for i, label in zip(ids, _labels(table), strict=True) if not validator.is_valid(label)]
    if invalid:
        raise ValueError(f"{len(invalid)} labels fail schema v2, first {invalid[:5]}")
    order = np.arange(table.num_rows) if seed is None else np.random.default_rng(seed).permutation(table.num_rows)
    if drop_illegible:
        marked = [_illegible(m) for m in table.column("metadata").to_pylist()]
        order = np.array(
            [i for i in order if not (annotations.get(ids[i], {}).get("illegible") or marked[i])], dtype=int
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(out, table.schema) as writer:
        for start in range(0, len(order), ROWS_PER_WRITE):
            # one-row slices are zero-copy views; ``take`` would first concatenate whole columns past 2 GiB
            rows = [table.slice(int(i), 1) for i in order[start : start + ROWS_PER_WRITE]]
            batch = _annotated(pa.concat_tables(rows).combine_chunks(), annotations)
            writer.write_table(_reprompted(batch, prompt))
    return [ids[i] for i in order]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=None, help="shuffle seed; without it the rows keep their order")
    parser.add_argument("--annotations", type=Path, nargs="*", default=(), help="JSON lines merged into metadata")
    parser.add_argument("--drop-illegible", action="store_true", help="leave out rows annotated illegible")
    parser.add_argument("--prompt", type=Path, default=None, help="prompt file every user turn is rewritten to")
    args = parser.parse_args()
    prompt = args.prompt.read_text(encoding="utf-8").strip() if args.prompt else None
    ids = combine(args.inputs, args.out, args.seed, load_annotations(args.annotations), args.drop_illegible, prompt)
    logger.info("%s: %d rows from %s", args.out, len(ids), [str(p) for p in args.inputs])


if __name__ == "__main__":
    main()
