"""Review gallery of a built split: one self-contained HTML page whose thumbnails are data URIs, each with the
metadata a reviewer checks (family, channel, severity, activity, legibility) and the key label fields.

python -m invoice_vlm.gen.gallery <split dir with labels.jsonl> <out.html> [--n 40] [--width 520]
"""

import argparse
import base64
import html
import io
import json
import logging
from pathlib import Path

from PIL import Image

from invoice_vlm.gen.contact_sheet import pick_varied

logger = logging.getLogger(__name__)

PAGE = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>{title}</title>
<style>
body {{ font: 13px/1.4 system-ui, sans-serif; margin: 16px; background: #f3f3f1; color: #222; }}
h1 {{ font-size: 18px; margin: 0 0 4px; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax({width}px, 1fr)); gap: 14px; }}
figure {{ margin: 0; background: #fff; border: 1px solid #ddd; border-radius: 6px; padding: 8px; }}
img {{ width: 100%; height: auto; display: block; border: 1px solid #eee; cursor: zoom-in; }}
figcaption {{ margin-top: 6px; font-size: 12px; }}
.k {{ color: #666; }}
.bad {{ color: #b00; font-weight: bold; }}
code {{ font-size: 11px; }}
</style></head><body>
<h1>{title}</h1><p>{summary}</p>
<div class="grid">{cells}</div>
<script>
document.querySelectorAll("img").forEach(i => i.onclick = () => window.open().document.write(
  '<img src="' + i.dataset.full + '" style="max-width:100%">'));
</script>
</body></html>
"""


def _data_uri(path: Path, width: int, quality: int) -> str:
    img = Image.open(path).convert("RGB")
    img.thumbnail((width, width * 3))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _caption(record: dict) -> str:
    m, label = record["metadata"], record["label"]
    legibility = m.get("legibility") or {}
    cap = legibility.get("effective_cap_px")
    supplier = label.get("supplier") or {}
    rows = [
        f"<b>{html.escape(record['id'])}</b> · {m['template_family']} · {m['channel']}/{m.get('severity', '-')}",
        f"<span class='k'>tipo</span> {label['document_type']} · <span class='k'>régimen</span> {m['regime']}"
        f" · <span class='k'>sector</span> {m['sector']}/{m.get('activity') or '-'}",
        f"<span class='k'>emisor</span> {html.escape(str(supplier.get('name')))} · "
        f"<code>{html.escape(str(supplier.get('tax_id')))}</code>",
        f"<span class='k'>nº</span> <code>{html.escape(str(label.get('invoice_number')))}</code> · "
        f"<span class='k'>fecha</span> {label.get('issue_date')} · <span class='k'>vence</span> {label.get('due_date')}"
        f" · <span class='k'>total</span> <b>{label.get('total')}</b> {label.get('currency')}",
        f"<span class='k'>legibilidad</span> {cap if cap is None else round(cap, 1)} px"
        + (" <span class='bad'>ILEGIBLE</span>" if m.get("illegible") else ""),
    ]
    return "<br>".join(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--n", type=int, default=40)
    parser.add_argument("--width", type=int, default=520)
    args = parser.parse_args()
    with open(args.split_dir / "labels.jsonl", encoding="utf-8") as f:
        records = [json.loads(line) for line in f]
    chosen = pick_varied(records, args.n)
    cells = []
    for r in chosen:
        thumb = _data_uri(Path(r["image"]), args.width, 80)
        full = _data_uri(Path(r["image"]), 1400, 85)
        cells.append(
            f'<figure><img src="{thumb}" data-full="{full}" alt=""><figcaption>{_caption(r)}</figcaption></figure>'
        )
    channels: dict[str, int] = {}
    for r in chosen:
        channels[r["metadata"]["channel"]] = channels.get(r["metadata"]["channel"], 0) + 1
    summary = f"{len(chosen)} de {len(records)} muestras · " + " · ".join(
        f"{k} {v}" for k, v in sorted(channels.items())
    )
    title = f"Galería {args.split_dir.parent.name}/{args.split_dir.name}"
    args.out.write_text(PAGE.format(title=title, summary=summary, width=args.width, cells="".join(cells)), "utf-8")
    logger.info("%s: %d samples, %.1f MB", args.out, len(chosen), args.out.stat().st_size / 1e6)


if __name__ == "__main__":
    main()
