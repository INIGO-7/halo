"""CLI: rewrite a schema v1 run's predictions as schema v2, so a v1 model is scored against v2 labels.

python -m invoice_vlm.eval.upgrade_predictions --run <v1 run dir> --out <new run dir>
Each parsed object gets `schema_version` "2" and `other_charges` null; nothing else changes, so a v1 model
never answers no_factura and the v2 routing metrics measure exactly that. The input run is left untouched.
"""

import argparse
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from invoice_vlm.eval.contracts import CONTRACTS
from invoice_vlm.eval.extraction import extract_json
from invoice_vlm.eval.records import PREDICTIONS_NAME, RUN_METADATA_NAME, file_sha256, read_jsonl

logger = logging.getLogger(__name__)

UPGRADE = "schema_v1_to_v2"


def upgrade_prediction(record: dict) -> dict:
    """The record with its parsed object rewritten as v2 in `raw`; the v1 text is kept as `raw_v1`.

    A record with no parsable object is returned unchanged: it scores as unparsed under either contract.
    """
    extraction = extract_json(record.get("raw"), CONTRACTS["1"].schema_path)
    if extraction.obj is None:
        return record
    upgraded = {**extraction.obj, "schema_version": "2", "other_charges": None}
    return {**record, "raw": json.dumps(upgraded, ensure_ascii=False), "raw_v1": record["raw"]}


def upgrade_run(run_dir: Path, out_dir: Path) -> dict:
    """Write the upgraded predictions.jsonl and a run.json that records the conversion; return the run.json.

    Raises FileExistsError rather than overwrite a run already in `out_dir`.
    """
    source = run_dir / PREDICTIONS_NAME
    target = out_dir / PREDICTIONS_NAME
    if target.exists():
        raise FileExistsError(f"{target} exists; give --out a new directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    records = [upgrade_prediction(record) for record in read_jsonl(source)]
    with target.open("w") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    meta_path = run_dir / RUN_METADATA_NAME
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    meta["conversion"] = {
        "applied": UPGRADE,
        "from_run": str(run_dir),
        "from_predictions_sha256": file_sha256(source),
        "set": {"schema_version": "2", "other_charges": None},
        "n_upgraded": sum("raw_v1" in record for record in records),
        "n_unparsed": sum("raw_v1" not in record for record in records),
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (out_dir / RUN_METADATA_NAME).write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True, help="directory holding the v1 predictions.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="new directory for the v2 predictions")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    conversion = upgrade_run(args.run, args.out)["conversion"]
    logger.info(
        "%d upgraded, %d unparsed; written to %s", conversion["n_upgraded"], conversion["n_unparsed"], args.out
    )


if __name__ == "__main__":
    main()
