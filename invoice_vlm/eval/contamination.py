"""CLI: check an eval split against the train split for template, label and image overlap.

Labels overlap when identical (a no_factura label, all nulls, says nothing about its document and is left to the
image check) or when they hold the same document (same supplier NIF and number, or the same
total with nearly the same lines, three or more); images when a 256-bit pHash puts them within a re-encoding of each other.

python -m invoice_vlm.eval.contamination --train <train>/labels.jsonl --eval <test>/labels.jsonl --out report.json
Exits 1 when any check finds overlap, so it can gate a data release.
"""

import argparse
import hashlib
import json
import logging
import sys
from collections import Counter, defaultdict
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image

from invoice_vlm.eval.contracts import NO_INVOICE
from invoice_vlm.eval.records import label_metadata, load_labels, resolve_image_path

logger = logging.getLogger(__name__)

# A 64-bit pHash only sees "light page on a background": distinct v1 documents fall at distance 0. At 256 bits,
# re-encoded or rescaled copies of one render measured <= 6 and distinct same-template v1 documents >= 8.
# A re-render of one label with other noise is the same-document label check's job.
PHASH_SIZE = 16
PHASH_MAX_DISTANCE = 6
# Two labels with the same total whose (description, amount) line multisets overlap this much are one document;
# the closest v1 val or test_heldout label to any train label measured 0.5. Short tickets share their few lines
# by chance (one "bocadillo envasado" at 3.75 across two issuers), so the rule needs this many lines.
LINE_JACCARD_MIN = 0.8
LINE_JACCARD_MIN_LINES = 3
_EXAMPLES = 20


def _label_digest(record: dict) -> str:
    return hashlib.sha256(json.dumps(record["label"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _line_multiset(label: dict) -> Counter:
    return Counter(
        (str(line.get("description") or "").upper().strip(), line.get("amount")) for line in label.get("lines") or []
    )


def _same_document(a: dict, b: dict) -> bool:
    supplier_a, supplier_b = (a.get("supplier") or {}).get("tax_id"), (b.get("supplier") or {}).get("tax_id")
    if (
        supplier_a
        and a.get("invoice_number")
        and (supplier_a, a["invoice_number"])
        == (
            supplier_b,
            b.get("invoice_number"),
        )
    ):
        return True
    lines_a, lines_b = _line_multiset(a), _line_multiset(b)
    if min(sum(lines_a.values()), sum(lines_b.values())) < LINE_JACCARD_MIN_LINES:
        return False
    union = sum((lines_a | lines_b).values())
    return a.get("total") == b.get("total") and sum((lines_a & lines_b).values()) / union >= LINE_JACCARD_MIN


def find_same_documents(train: list[dict], test: list[dict]) -> list[tuple[str, str]]:
    """(eval id, train id) for every pair of non-identical labels that describe the same document."""
    by_total, by_number = defaultdict(list), defaultdict(list)
    for record in train:
        by_total[record["label"].get("total")].append(record)
        by_number[record["label"].get("invoice_number")].append(record)
    pairs = []
    for record in test:
        candidates = {
            r["id"]: r
            for r in by_total[record["label"].get("total")] + by_number[record["label"].get("invoice_number")]
        }
        digest = _label_digest(record)
        pairs += [
            (record["id"], r["id"])
            for r in candidates.values()
            if _label_digest(r) != digest and _same_document(record["label"], r["label"])
        ]
    return pairs


def _phashes(labels_path: Path, records: list[dict]) -> np.ndarray:
    """One row of packed pHash bits per record."""
    rows = []
    for record in records:
        with Image.open(resolve_image_path(labels_path, record)) as image:
            rows.append(np.packbits(imagehash.phash(image.convert("L"), hash_size=PHASH_SIZE).hash.flatten()))
    return np.array(rows, dtype=np.uint8)


def find_near_duplicates(train: np.ndarray, test: np.ndarray, max_distance: int) -> list[tuple[int, int, int]]:
    """(test index, train index, distance) for every pair of packed hashes within `max_distance` bits."""
    pairs = []
    for j, h in enumerate(test):
        distances = np.bitwise_count(train ^ h).sum(axis=1)
        for i in np.flatnonzero(distances <= max_distance):
            pairs.append((j, int(i), int(distances[i])))
    return pairs


def check_contamination(train_path: Path, eval_path: Path, max_distance: int = PHASH_MAX_DISTANCE) -> dict:
    """Template-family overlap, identical labels, same-document labels and near-duplicate images."""
    train, test = load_labels(train_path), load_labels(eval_path)
    train_families = {label_metadata(r).get("template_family") for r in train} - {None}
    shared_families = sorted({label_metadata(r).get("template_family") for r in test} & train_families)
    train_digests = {_label_digest(r): r["id"] for r in train if r["label"].get("document_type") != NO_INVOICE}
    same_labels = [(r["id"], train_digests[d]) for r in test if (d := _label_digest(r)) in train_digests]
    n_no_invoice = sum(r["label"].get("document_type") == NO_INVOICE for r in test)
    same_documents = find_same_documents(train, test)
    near = find_near_duplicates(_phashes(train_path, train), _phashes(eval_path, test), max_distance)
    near_pairs = [{"eval": test[j]["id"], "train": train[i]["id"], "distance": d} for j, i, d in near]
    return {
        "train": str(train_path),
        "eval": str(eval_path),
        "n_train": len(train),
        "n_eval": len(test),
        "phash_bits": PHASH_SIZE * PHASH_SIZE,
        "phash_max_distance": max_distance,
        "line_jaccard_min": LINE_JACCARD_MIN,
        "shared_template_families": shared_families,
        "n_identical_labels": len(same_labels),
        "n_no_factura_image_only": n_no_invoice,
        "identical_labels": [{"eval": e, "train": t} for e, t in same_labels[:_EXAMPLES]],
        "n_same_documents": len(same_documents),
        "same_documents": [{"eval": e, "train": t} for e, t in same_documents[:_EXAMPLES]],
        "n_near_duplicate_images": len(near_pairs),
        "near_duplicate_images": near_pairs[:_EXAMPLES],
        "clean": not shared_families and not same_labels and not same_documents and not near_pairs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--eval", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-distance", type=int, default=PHASH_MAX_DISTANCE)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    report = check_contamination(args.train, args.eval, args.max_distance)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    logger.info(
        "%s: %d shared template families, %d identical labels, %d same-document labels, %d near-duplicate images",
        "clean" if report["clean"] else "CONTAMINATED",
        len(report["shared_template_families"]),
        report["n_identical_labels"],
        report["n_same_documents"],
        report["n_near_duplicate_images"],
    )
    sys.exit(0 if report["clean"] else 1)


if __name__ == "__main__":
    main()
