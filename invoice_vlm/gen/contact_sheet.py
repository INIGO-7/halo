"""Contact sheet of a built split: a grid of varied samples (distinct families, channels and regimes first).

python -m invoice_vlm.gen.contact_sheet <split dir with labels.jsonl> <out.png> [--n 12]
"""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CELL = (520, 720)
COLUMNS = 4
CAPTION_HEIGHT = 44
CAPTION_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def pick_varied(records: list[dict], n: int) -> list[dict]:
    """Greedy: each pick maximizes how many of its family, channel and regime are not yet shown."""
    chosen: list[dict] = []
    seen: dict[str, set] = {"template_family": set(), "channel": set(), "regime": set()}
    pool = list(records)
    while pool and len(chosen) < n:
        best = max(pool, key=lambda r: sum(r["metadata"][k] not in v for k, v in seen.items()))
        pool.remove(best)
        chosen.append(best)
        for k, v in seen.items():
            v.add(best["metadata"][k])
    return chosen


def build_sheet(records: list[dict]) -> Image.Image:
    rows = (len(records) + COLUMNS - 1) // COLUMNS
    sheet = Image.new("RGB", (COLUMNS * CELL[0], rows * (CELL[1] + CAPTION_HEIGHT)), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(CAPTION_FONT, 16)
    except OSError:
        font = ImageFont.load_default()
    for i, r in enumerate(records):
        x, y = (i % COLUMNS) * CELL[0], (i // COLUMNS) * (CELL[1] + CAPTION_HEIGHT)
        img = Image.open(r["image"]).convert("RGB")
        img.thumbnail((CELL[0] - 10, CELL[1] - 10))
        sheet.paste(img, (x + (CELL[0] - img.width) // 2, y + (CELL[1] - img.height) // 2))
        m = r["metadata"]
        draw.text((x + 8, y + CELL[1] + 2), f"{m['template_family']} · {m['channel']}", fill="black", font=font)
        draw.text(
            (x + 8, y + CELL[1] + 22), f"{m['sector']} · {m['regime']} · {m['n_lines']} líneas", fill="#444", font=font
        )
    return sheet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--n", type=int, default=12)
    args = parser.parse_args()
    records = [json.loads(line) for line in (args.split_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()]
    build_sheet(pick_varied(records, args.n)).save(args.out)


if __name__ == "__main__":
    main()
