"""Contamination check on tiny splits: re-encoded images, shared templates and same-document labels are caught,
and two distinct tickets with one layout are not."""

import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from invoice_vlm.eval.contamination import check_contamination

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _invoice_image(path, seed):
    rng = np.random.default_rng(seed)
    image = Image.new("L", (256, 320), 255)
    draw = ImageDraw.Draw(image)
    for _ in range(30):
        x, y = rng.integers(0, 200), rng.integers(0, 300)
        draw.rectangle([x, y, x + rng.integers(10, 50), y + 6], fill=0)
    image.save(path)
    return image


def _write_split(directory, records):
    directory.mkdir()
    with (directory / "labels.jsonl").open("w") as f:
        for record in records:
            f.write(json.dumps(record) + "\n")
    return directory / "labels.jsonl"


def _record(doc_id, family, total):
    return {"id": doc_id, "image": f"{doc_id}.png", "template_family": family, "label": {"total": total}}


def test_clean_splits_pass(tmp_path):
    train = _write_split(tmp_path / "train", [_record("a", "f1", "1.00"), _record("b", "f2", "2.00")])
    test = _write_split(tmp_path / "test", [_record("c", "f3", "3.00")])
    for doc_id, seed, split in (("a", 1, "train"), ("b", 2, "train"), ("c", 3, "test")):
        _invoice_image(tmp_path / split / f"{doc_id}.png", seed)
    assert check_contamination(train, test)["clean"]


def test_near_duplicate_shared_template_and_identical_label_are_caught(tmp_path):
    train = _write_split(tmp_path / "train", [_record("a", "f1", "1.00"), _record("b", "f2", "2.00")])
    test = _write_split(tmp_path / "test", [_record("c", "f1", "9.00"), _record("d", "f9", "2.00")])
    original = _invoice_image(tmp_path / "train" / "a.png", 1)
    _invoice_image(tmp_path / "train" / "b.png", 2)
    original.resize((240, 300)).save(tmp_path / "test" / "c.png", quality=70)
    _invoice_image(tmp_path / "test" / "d.png", 4)
    report = check_contamination(train, test)
    assert not report["clean"]
    assert report["shared_template_families"] == ["f1"]
    assert report["identical_labels"] == [{"eval": "d", "train": "b"}]
    assert [(p["eval"], p["train"]) for p in report["near_duplicate_images"]] == [("c", "a")]


def _document(doc_id, total, lines, number="F-1", supplier="B00000000"):
    label = {
        "supplier": {"tax_id": supplier},
        "invoice_number": number,
        "total": total,
        "lines": [{"description": d, "amount": a} for d, a in lines],
    }
    return {"id": doc_id, "image": f"{doc_id}.png", "template_family": "f1", "label": label}


def test_two_photographed_tickets_are_not_near_duplicates(tmp_path):
    # Two distinct v1 tickets, from different families, that a 64-bit pHash put 6 bits apart.
    train = _write_split(tmp_path / "train", [_record("a", "f1", "1.00")])
    test = _write_split(tmp_path / "test", [_record("b", "f2", "2.00")])
    shutil.copy(FIXTURES / "ticket_a.jpg", tmp_path / "train" / "a.png")
    shutil.copy(FIXTURES / "ticket_b.jpg", tmp_path / "test" / "b.png")
    assert check_contamination(train, test)["near_duplicate_images"] == []


def test_same_document_with_a_changed_field_is_caught(tmp_path):
    lines = [("CAFE", "1.50"), ("TOSTADA", "2.20"), ("ZUMO", "3.00"), ("AGUA", "1.00"), ("PAN", "0.80")]
    original = _document("a", "8.50", lines, number="T-7")
    # One-line tickets of two issuers can share their only line and total by chance.
    ticket = _document("e", "3.75", [("BOCADILLO", "3.75")], number="T-1", supplier="B33333333")
    near = _document("b", "8.50", lines, number="T-8", supplier="B11111111")
    renumbered = _document("c", "99.00", [("OTRO", "99.00")], number="T-7")
    unrelated = _document("d", "8.50", [("CAFE", "1.50"), ("MENU", "7.00")], number="T-9", supplier="B22222222")
    chance = _document("f", "3.75", [("BOCADILLO", "3.75")], number="S-5", supplier="B44444444")
    train = _write_split(tmp_path / "train", [original, ticket])
    test = _write_split(tmp_path / "test", [near, renumbered, unrelated, chance])
    for doc_id, split in (("a", "train"), ("e", "train"), ("b", "test"), ("c", "test"), ("d", "test"), ("f", "test")):
        _invoice_image(tmp_path / split / f"{doc_id}.png", ord(doc_id))
    report = check_contamination(train, test)
    assert report["same_documents"] == [{"eval": "b", "train": "a"}, {"eval": "c", "train": "a"}]


def test_no_factura_labels_are_left_to_the_image_check(tmp_path):
    # Every no_factura label is the same all-null object; equal labels say nothing about equal documents.
    blank = {"document_type": "no_factura", "total": None}
    train = _write_split(tmp_path / "train", [{"id": "a", "image": "a.png", "template_family": "f1", "label": blank}])
    test = _write_split(tmp_path / "test", [{"id": "b", "image": "b.png", "template_family": "f2", "label": blank}])
    original = _invoice_image(tmp_path / "train" / "a.png", 1)
    _invoice_image(tmp_path / "test" / "b.png", 2)
    report = check_contamination(train, test)
    assert report["clean"] and report["n_no_factura_image_only"] == 1
    original.save(tmp_path / "test" / "b.png")
    assert [(p["eval"], p["train"]) for p in check_contamination(train, test)["near_duplicate_images"]] == [("b", "a")]
