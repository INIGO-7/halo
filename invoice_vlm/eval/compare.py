"""Paired comparison of two scored runs on the same split: channel-weighted B − A per metric and per field.

python -m invoice_vlm.eval.compare --a <run A>/eval/per_doc.jsonl --b <run B>/eval/per_doc.jsonl --out <file.md>
Writes the Markdown table and, beside it, the same numbers as JSON.
"""

import argparse
import json
import logging
from pathlib import Path

from invoice_vlm.eval.aggregation import paired_difference
from invoice_vlm.eval.records import read_jsonl
from invoice_vlm.eval.scoring import DocScore

logger = logging.getLogger(__name__)


def load_scores(path: Path) -> list[DocScore]:
    """A per_doc.jsonl back as DocScores, sorted by id so two runs of one split line up."""
    return sorted((DocScore(**row) for row in read_jsonl(path)), key=lambda s: s.id)


def render_comparison(diff: dict, name_a: str, name_b: str) -> str:
    def pct(value: float) -> str:
        return "n/a" if value != value else f"{100 * value:.1f}"

    def signed(value: float) -> str:
        return "n/a" if value != value else f"{100 * value:+.1f}"

    discordant = diff["doc_exact_discordant"]
    out = [
        f"A = `{name_a}`, B = `{name_b}`, {diff['n_docs']} documents, channel-weighted, paired bootstrap "
        f"{int(100 * diff['bootstrap']['confidence'])} % CI ({diff['bootstrap']['replicates']} replicates, "
        f"seed {diff['bootstrap']['seed']}).",
        "",
        "| metric | A | B | B − A | CI |",
        "|---|---|---|---|---|",
    ]
    for name, m in diff["metrics"].items():
        ci = f"{signed(m['ci_low'])} – {signed(m['ci_high'])}"
        out.append(f"| {name} | {pct(m['a'])} | {pct(m['b'])} | {signed(m['delta'])} | {ci} |")
    out += [
        "",
        f"doc_exact discordant documents: {discordant['a_only']} right only in A, {discordant['b_only']} only in B.",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--a", type=Path, required=True, help="per_doc.jsonl of the reference run")
    parser.add_argument("--b", type=Path, required=True, help="per_doc.jsonl of the candidate run")
    parser.add_argument("--out", type=Path, required=True, help="Markdown output; JSON goes beside it")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    diff = paired_difference(load_scores(args.a), load_scores(args.b))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(json.dumps(diff, indent=2) + "\n")
    args.out.write_text(render_comparison(diff, args.a.parent.parent.name, args.b.parent.parent.name))
    logger.info("%s", args.out.read_text())


if __name__ == "__main__":
    main()
