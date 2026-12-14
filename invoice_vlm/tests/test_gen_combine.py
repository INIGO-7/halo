"""combine: concatenation, fixed-seed shuffle, and refusal of duplicate ids or labels outside schema v2."""

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from invoice_vlm.gen.build import sft_messages
from invoice_vlm.gen.combine import combine
from invoice_vlm.gen.semantic import _no_factura_label


def _write(path, ids, label):
    rows = {"id": ids, "messages": [sft_messages(None, label) for _ in ids], "metadata": ["{}" for _ in ids]}
    pq.write_table(pa.table(rows), path)
    return path


def test_combine_shuffles_every_row_once_with_a_fixed_seed(tmp_path):
    label = _no_factura_label()
    a = _write(tmp_path / "a.parquet", [f"a{i}" for i in range(20)], label)
    b = _write(tmp_path / "b.parquet", [f"b{i}" for i in range(10)], label)
    first = combine([a, b], tmp_path / "x.parquet", seed=4)
    second = combine([a, b], tmp_path / "y.parquet", seed=4)
    assert pq.read_table(tmp_path / "x.parquet").column("id").to_pylist() == first
    assert sorted(first) == sorted([f"a{i}" for i in range(20)] + [f"b{i}" for i in range(10)])
    assert first == second and first[:20] != [f"a{i}" for i in range(20)]


def test_combine_refuses_duplicate_ids(tmp_path):
    label = _no_factura_label()
    a = _write(tmp_path / "a.parquet", ["x", "y"], label)
    b = _write(tmp_path / "b.parquet", ["y"], label)
    with pytest.raises(ValueError, match="duplicate"):
        combine([a, b], tmp_path / "out.parquet", seed=0)


def test_combine_refuses_a_label_outside_the_schema(tmp_path):
    label = {**_no_factura_label(), "regime_notes": "foreign"}
    a = _write(tmp_path / "a.parquet", ["x"], label)
    with pytest.raises(ValueError, match="schema"):
        combine([a], tmp_path / "out.parquet", seed=0)
    assert not (tmp_path / "out.parquet").exists()


def test_combine_merges_annotations_and_drops_the_illegible(tmp_path):
    label = _no_factura_label()
    a = _write(tmp_path / "a.parquet", ["x", "y", "z"], label)
    notes = {"x": {"illegible": True, "legibility": {"cap_px": 3.1}}, "y": {"illegible": False}}
    kept = combine([a], tmp_path / "train.parquet", seed=None, annotations=notes, drop_illegible=True)
    assert kept == ["y", "z"]
    marked = combine([a], tmp_path / "val.parquet", seed=None, annotations=notes)
    metadata = [json.loads(m) for m in pq.read_table(tmp_path / "val.parquet").column("metadata").to_pylist()]
    assert marked == ["x", "y", "z"] and metadata[0] == {"illegible": True, "legibility": {"cap_px": 3.1}}
    assert metadata[2] == {}


def test_combine_rewrites_the_prompt_and_keeps_the_label(tmp_path):
    label = _no_factura_label()
    a = _write(tmp_path / "a.parquet", ["x", "y"], label)
    combine([a], tmp_path / "out.parquet", seed=None, prompt="Nuevo prompt.")
    for messages in pq.read_table(tmp_path / "out.parquet").column("messages").to_pylist():
        user, assistant = messages
        assert [p["text"] for p in user["content"]] == [None, "Nuevo prompt."]
        assert json.loads(assistant["content"][0]["text"]) == label


def test_combine_drops_rows_whose_metadata_marks_them_illegible(tmp_path):
    label = _no_factura_label()
    rows = {
        "id": ["x", "y"],
        "messages": [sft_messages(None, label)] * 2,
        "metadata": [json.dumps({"illegible": True}), json.dumps({"illegible": False})],
    }
    pq.write_table(pa.table(rows), tmp_path / "a.parquet")
    assert combine([tmp_path / "a.parquet"], tmp_path / "out.parquet", seed=None, drop_illegible=True) == ["y"]
