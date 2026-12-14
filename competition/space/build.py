"""Builds the static Hugging Face Space: the SpeedyOCR landing page, the writeup page and their assets.

    python3 competition/space/build.py --out <dir> [--examples ~/halo-data/space-examples]
    hf upload INIGOGGLLTN-00/invoices-es-halo <dir> . --repo-type space

The landing's result numbers and the writeup's charts are both read from WRITEUP.md's tables, so neither page can
disagree with the writeup. Needs markdown-it-py and Pillow.
"""

import argparse
import html
import json
import logging
import re
import shutil
from pathlib import Path

from markdown_it import MarkdownIt
from PIL import Image

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
DEMO_URL = "https://inigofernandezsopena--invoices-es-demo-gateway.us-east.modal.run"
OURS = "#e6542c"
OTHER = "#a9a9a6"
ROW_H = 26
LABEL_W = 330
BAR_W = 360
THUMB_WIDTH = 420
DOC_WIDTH = 1100
# The landing names no company: hosted baselines get a neutral label, and a row left out of this map is not shown.
DEV_LABELS = {
    "Qwen3.5-9B base": ("Qwen3.5-9B base", "base"),
    "Qwen3.5-35B-A3B base": ("Qwen3.5-35B-A3B base", "base"),
    "Mistral Large 4": ("Hosted API model A", "api"),
    "Ours, 9B, step 500": ("SpeedyOCR 9B (LoRA)", "ours"),
    "Ours, 35B-A3B, step 1000": ("SpeedyOCR 35B-A3B", "ours"),
    "Meta Muse Spark 1.3, high reasoning (API)": ("Hosted API model B, reasoning", "api"),
    "Meta Muse Ember 1.1 (API)": ("Hosted API model C", "api"),
}


def _table_after(markdown: str, header: str) -> list[list[str]]:
    """The body rows of the first table whose header line starts with `header`, cells stripped of bold."""
    lines = markdown.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header))
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip().replace("**", "") for cell in line.strip("|").split("|")])
    return rows


def _number(cell: str) -> float:
    return float(re.match(r"\s*([\d.]+)", cell).group(1))


def _interval(cell: str) -> tuple[float, float] | None:
    found = re.search(r"\[([\d.]+), ([\d.]+)\]", cell)
    return (float(found.group(1)), float(found.group(2))) if found else None


def _bar_chart(title: str, bars: list[tuple[str, float, tuple[float, float] | None]], low: float) -> str:
    """A horizontal bar chart in SVG; bars are (label, value %, interval or None), ours drawn in OURS."""
    height = 40 + ROW_H * len(bars) + 30
    width = LABEL_W + BAR_W + 70
    scale = BAR_W / (100 - low)
    x = lambda v: LABEL_W + (v - low) * scale  # noqa: E731
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'font-family="system-ui, sans-serif" font-size="13" role="img" aria-label="{html.escape(title)}">',
        f'<text x="0" y="18" font-weight="600">{html.escape(title)}</text>',
    ]
    for tick in range(int(low), 101, 10):
        parts.append(f'<line x1="{x(tick)}" x2="{x(tick)}" y1="30" y2="{height - 26}" stroke="#e3e6ea"/>')
        parts.append(f'<text x="{x(tick)}" y="{height - 10}" text-anchor="middle" fill="#5b6470">{tick}</text>')
    for i, (label, value, interval) in enumerate(bars):
        y = 36 + i * ROW_H
        color = OURS if label.startswith("Ours") else OTHER
        parts.append(f'<text x="{LABEL_W - 8}" y="{y + 15}" text-anchor="end">{html.escape(label)}</text>')
        parts.append(f'<rect x="{LABEL_W}" y="{y + 3}" width="{x(value) - LABEL_W:.1f}" height="{ROW_H - 8}" '
                     f'fill="{color}" rx="2"/>')  # fmt: skip
        end = x(value)
        if interval:
            lo, hi = x(interval[0]), x(interval[1])
            mid = y + ROW_H / 2 - 1
            parts.append(f'<line x1="{lo:.1f}" x2="{hi:.1f}" y1="{mid}" y2="{mid}" stroke="#222"/>')
            parts.append(f'<line x1="{lo:.1f}" x2="{lo:.1f}" y1="{mid - 4}" y2="{mid + 4}" stroke="#222"/>')
            parts.append(f'<line x1="{hi:.1f}" x2="{hi:.1f}" y1="{mid - 4}" y2="{mid + 4}" stroke="#222"/>')
            end = max(end, hi)
        parts.append(f'<text x="{end + 6:.1f}" y="{y + 15}" fill="#222">{value:.1f}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def build_charts(markdown: str, out: Path) -> None:
    charts = out / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    real = _table_after(markdown, "| Model | doc_exact on 140 real documents")
    bars = [(r[0], _number(r[1]), _interval(r[1])) for r in real]
    (charts / "real-dev.svg").write_text(
        _bar_chart("doc_exact on the real development set (%), 140 documents", sorted(bars, key=lambda b: b[1]), 50)
    )
    channels = _table_after(markdown, "| Channel | n | Base | Ours |")
    bars = []
    for channel, n, base, ours in channels:
        bars += [
            (f"Base, {channel} (n = {n})", _number(base), None),
            (f"Ours, {channel} (n = {n})", _number(ours), None),
        ]
    (charts / "realtest2.svg").write_text(
        _bar_chart("doc_exact on realtest2 by channel (%), 137 held-out real documents", bars, 50)
    )
    s201 = _table_after(markdown, "| Model | doc_exact | 95 % CI |")
    bars = [(r[0], _number(r[1]), _interval(r[2])) for r in s201]
    (charts / "s201.svg").write_text(
        _bar_chart("doc_exact on s201, 300 synthetic documents of held-out families (%)", bars, 70)
    )


def build_results(markdown: str) -> dict:
    """The landing's result numbers, each read from a WRITEUP.md table."""
    realtest = [
        {"metric": r[0], "base": _number(r[1]), "ours": _number(r[2]), "delta": r[3]}
        for r in _table_after(markdown, "| Metric | Qwen3.5-35B-A3B base | Ours |")
    ]
    channels = [
        {"channel": r[0], "n": int(r[1]), "base": _number(r[2]), "ours": _number(r[3])}
        for r in _table_after(markdown, "| Channel | n | Base | Ours |")
    ]
    official = {
        ("ours" if r[0] == "Ours" else "base"): {"seeds": [_number(c) for c in r[1:4]], "mean": _number(r[4])}
        for r in _table_after(markdown, "| Model | Seed 0 | Seed 1 | Seed 2 | Mean doc_exact |")
    }
    dev_rows = {r[0]: r[1] for r in _table_after(markdown, "| Model | doc_exact on 140 real documents")}
    missing = set(DEV_LABELS) - set(dev_rows)
    if missing:
        raise KeyError(f"WRITEUP.md's development-set table has no row {sorted(missing)}; update DEV_LABELS")
    dev = [
        {"label": label, "kind": kind, "value": _number(dev_rows[row])} for row, (label, kind) in DEV_LABELS.items()
    ]
    return {"realtest2": realtest, "channels": channels, "official": official, "dev": dev}


def build_images(examples: Path, out: Path) -> None:
    """Originals for the zoom view, plus WebP renditions for the cards and the monitor."""
    shutil.copytree(examples / "images", out / "images")
    for folder, width in (("thumbs", THUMB_WIDTH), ("docs", DOC_WIDTH)):
        (out / folder).mkdir()
        for source in sorted((examples / "images").iterdir()):
            image = Image.open(source).convert("RGB")
            if image.width > width:
                image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
            image.save(out / folder / f"{source.stem}.webp", "WEBP", quality=82, method=6)


def build(out: Path, examples: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    markdown = (HERE / "WRITEUP.md").read_text()
    build_charts(markdown, out)
    writeup_html = MarkdownIt("commonmark").enable("table").render(markdown)
    (out / "writeup.html").write_text((HERE / "writeup.html").read_text().replace("{{WRITEUP}}", writeup_html))
    results = json.dumps(build_results(markdown), ensure_ascii=False)
    samples = json.loads((examples / "examples.json").read_text())["examples"]
    # Inline the public samples so the demo also opens directly from a local build.
    data = json.dumps(samples, ensure_ascii=False).replace("<", r"\u003c")
    landing = (HERE / "index.html").read_text().replace("{{SAMPLES}}", data)
    shutil.copytree(HERE / "assets", out / "assets")
    (out / "index.html").write_text(landing.replace("{{DEMO_URL}}", DEMO_URL).replace("{{RESULTS_JSON}}", results))
    for name in ("app.js", "particles.js", "style.css"):
        shutil.copy(HERE / name, out / name)
    shutil.copy(HERE / "SPACE_README.md", out / "README.md")
    shutil.copy(examples / "examples.json", out / "examples.json")
    build_images(examples, out)
    logger.info("Built %s with %d examples", out, len(samples))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--examples", type=Path, default=Path.home() / "halo-data" / "space-examples")
    args = parser.parse_args()
    build(args.out, args.examples)


if __name__ == "__main__":
    main()
