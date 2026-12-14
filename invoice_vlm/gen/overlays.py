"""Marks added to the printed page before it is scanned or photographed: an ink stamp, handwritten notes (a
remark, a check mark, a ring around a figure) and a faint watermark. Stamps and handwriting go on paper only
(scan, photo); the watermark goes on any channel. No stamp or stroke touches a label field's box; the watermark is
faint enough to leave every field legible underneath."""

import datetime as dt
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from invoice_vlm.gen.distributions import probability

Box = tuple[float, float, float, float]

INK_RGB = {"blue": (35, 60, 160), "red": (175, 35, 40), "purple": (95, 45, 130), "black": (30, 30, 35)}
PEN_RGB = {"blue": (25, 45, 140), "black": (25, 25, 30), "red": (165, 30, 35)}
STAMP_WORDS = ("PAGADO", "RECIBIDO", "CONTABILIZADO", "ENTRADA", "REGISTRADO", "CONFORME", "ARCHIVADO", "COBRADO")
WATERMARK_WORDS = ("COPIA", "DUPLICADO", "ORIGINAL", "COPIA CLIENTE", "BORRADOR", "NO VÁLIDO COMO ORIGINAL")
NOTES = (
    "OK", "Pagado", "Revisado", "Contabilizar", "Archivar", "Pendiente", "Conforme", "Visto", "A cuenta", "Urgente",
    "Ver albarán", "Dpto. compras", "Reclamar", "Pasar a pago",
)  # fmt: skip
MONTHS = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")
FIELD_MARGIN_MM = 1.5
PLACEMENT_TRIES = 40


def font_file(pattern: str) -> str:
    path = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, check=True).stdout
    if not path:
        raise RuntimeError(f"fontconfig found no font for {pattern!r}; install fonts-dejavu and fonts-urw-base35")
    return path


STAMP_FONTS = tuple(font_file(p) for p in ("DejaVu Sans:bold", "Liberation Sans:bold", "Liberation Serif:bold"))
HAND_FONT = font_file("Z003")


def _intersects(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _grow(box: Box, by: float) -> Box:
    return box[0] - by, box[1] - by, box[2] + by, box[3] + by


def _place(size: tuple[int, int], page: tuple[int, int], blocked: list[Box], rng: np.random.Generator):
    """Top-left corner of a ``size`` patch inside ``page`` that touches no ``blocked`` box, or None."""
    w, h = size
    if w >= page[0] or h >= page[1]:
        return None
    for _ in range(PLACEMENT_TRIES):
        x, y = int(rng.integers(0, page[0] - w)), int(rng.integers(0, page[1] - h))
        if not any(_intersects((x, y, x + w, y + h), b) for b in blocked):
            return x, y
    return None


def _rough(alpha: np.ndarray, rng: np.random.Generator, gaps: float) -> np.ndarray:
    """Ink alpha with blotchy gaps, as a rubber stamp prints."""
    noise = rng.random((max(alpha.shape[0] // 6, 2), max(alpha.shape[1] // 6, 2))).astype(np.float32)
    noise = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).resize(alpha.shape[::-1], Image.BILINEAR))
    keep = np.clip((noise / 255.0 - gaps) / 0.25, 0, 1)
    return alpha * (0.55 + 0.45 * keep) * (keep > 0.05)


def _multiply(page: np.ndarray, alpha: np.ndarray, rgb: tuple[int, int, int], at: tuple[int, int]) -> None:
    """Multiply-blend ink of colour ``rgb`` with coverage ``alpha`` (0–1) onto ``page`` at ``at``, in place."""
    x, y = at
    h, w = alpha.shape
    region = page[y : y + h, x : x + w].astype(np.float32)
    tint = 1 - alpha[..., None] * (1 - np.asarray(rgb, np.float32) / 255.0)
    page[y : y + h, x : x + w] = np.clip(region * tint, 0, 255).astype(np.uint8)


def _rotated_alpha(layer: Image.Image, angle: float) -> np.ndarray:
    rotated = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    alpha = np.asarray(rotated, np.float32) / 255.0
    ys, xs = np.nonzero(alpha > 0.02)
    return alpha[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def _stamp(rng: np.random.Generator, px_mm: float, issue: dt.date) -> tuple[np.ndarray, dict]:
    word = str(rng.choice(STAMP_WORDS))
    shape = str(rng.choice(["box", "box_date", "oval"], p=[0.4, 0.4, 0.2]))
    font_px = max(int(rng.uniform(3.5, 6.0) * px_mm), 10)
    font = ImageFont.truetype(str(rng.choice(STAMP_FONTS)), font_px)
    stamped = issue + dt.timedelta(days=int(rng.integers(0, 40)))
    lines = [word] if shape != "box_date" else [word, f"{stamped.day:02d} {MONTHS[stamped.month - 1]} {stamped.year}"]
    sizes = [font.getbbox(t) for t in lines]
    text_w = max(b[2] - b[0] for b in sizes)
    line_h = int(font_px * 1.25)
    pad, stroke = int(font_px * 0.45), max(int(px_mm * rng.uniform(0.35, 0.7)), 2)
    w, h = text_w + 2 * pad + (text_w // 3 if shape == "oval" else 0), line_h * len(lines) + 2 * pad
    layer = Image.new("L", (w + 2 * stroke, h + 2 * stroke), 0)
    draw = ImageDraw.Draw(layer)
    frame = (stroke // 2, stroke // 2, w + stroke, h + stroke)
    if shape == "oval":
        draw.ellipse(frame, outline=255, width=stroke)
    else:
        draw.rounded_rectangle(frame, radius=int(pad * rng.uniform(0, 0.8)), outline=255, width=stroke)
        if rng.random() < 0.4:
            inset = stroke * 2
            draw.rounded_rectangle(_grow(frame, -inset), radius=0, outline=255, width=max(stroke // 2, 1))
    for i, (text, bbox) in enumerate(zip(lines, sizes, strict=True)):
        tx = (layer.width - (bbox[2] - bbox[0])) // 2 - bbox[0]
        ty = stroke + pad + i * line_h + (line_h - font_px) // 2 - bbox[1] // 2
        draw.text((tx, ty), text, fill=255, font=font)
    angle = float(rng.uniform(-28, 28))
    alpha = _rough(_rotated_alpha(layer, angle), rng, gaps=float(rng.uniform(0.0, 0.35)))
    strength = float(rng.uniform(0.55, 0.9))
    color = str(rng.choice(["blue", "red", "purple"], p=[0.5, 0.35, 0.15]))
    return alpha * strength, {"type": "stamp", "shape": shape, "word": word, "color": color, "angle": round(angle, 1)}


def _handwriting(rng: np.random.Generator, px_mm: float, issue: dt.date) -> tuple[np.ndarray, dict]:
    note = str(rng.choice(NOTES))
    if rng.random() < 0.35:
        paid = issue + dt.timedelta(days=int(rng.integers(0, 60)))
        note = f"{note} {paid.day}/{paid.month}" + (f"/{paid.year % 100:02d}" if rng.random() < 0.5 else "")
    font_px = max(int(rng.uniform(4.0, 7.0) * px_mm), 12)
    font = ImageFont.truetype(HAND_FONT, font_px)
    width = int(font.getlength(note) * 1.15) + font_px
    layer = Image.new("L", (width, font_px * 2), 0)
    draw = ImageDraw.Draw(layer)
    x, baseline = font_px * 0.3, font_px * 0.4
    for ch in note:
        glyph = Image.new("L", (font_px * 2, font_px * 2), 0)
        ImageDraw.Draw(glyph).text((font_px * 0.5, font_px * 0.3), ch, fill=255, font=font)
        glyph = glyph.rotate(float(rng.normal(0, 6)), resample=Image.BICUBIC)
        dy = baseline + rng.normal(0, font_px * 0.04)
        layer.paste(255, (int(x - font_px * 0.5), int(dy - font_px * 0.3)), glyph)
        x += font.getlength(ch) * rng.uniform(0.95, 1.12)
    if rng.random() < 0.3:
        y = int(font_px * 1.55)
        draw.line([(font_px * 0.3, y), (x, y + rng.normal(0, font_px * 0.1))], fill=255, width=max(font_px // 12, 2))
    angle = float(rng.normal(0, 5))
    alpha = np.minimum(_rotated_alpha(layer, angle) * float(rng.uniform(0.75, 1.0)), 1.0)
    color = str(rng.choice(list(PEN_RGB), p=[0.6, 0.3, 0.1]))
    return alpha, {"type": "note", "text": note, "color": color, "angle": round(angle, 1)}


def _check_mark(rng: np.random.Generator, px_mm: float) -> tuple[np.ndarray, dict]:
    size = int(rng.uniform(5, 9) * px_mm)
    layer = Image.new("L", (size, size), 0)
    pts = [(size * 0.08, size * 0.55), (size * 0.38, size * 0.9), (size * 0.92, size * 0.1)]
    pts = [(x + rng.normal(0, size * 0.03), y + rng.normal(0, size * 0.03)) for x, y in pts]
    ImageDraw.Draw(layer).line(pts, fill=255, width=max(int(px_mm * 0.45), 2), joint="curve")
    color = str(rng.choice(list(PEN_RGB), p=[0.6, 0.3, 0.1]))
    return np.asarray(layer, np.float32) / 255.0, {"type": "check", "color": color}


def _ring_points(box: Box, pad: float, rng: np.random.Generator) -> list[tuple[float, float]]:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    rx, ry = (box[2] - box[0]) / 2 + pad * 1.4, (box[3] - box[1]) / 2 + pad
    start = rng.uniform(0, 2 * np.pi)
    turns = np.linspace(start, start + 2 * np.pi * rng.uniform(1.02, 1.15), 80)
    wobble = 1 + rng.normal(0, 0.025, len(turns)).cumsum() * 0.3
    return [(cx + rx * w * np.cos(t), cy + ry * w * np.sin(t)) for t, w in zip(turns, wobble, strict=True)]


def _ring(page: np.ndarray, field_boxes: list[Box], rng: np.random.Generator, px_mm: float) -> tuple[dict, Box] | None:
    """Circle one short field, in place, unless the ring would touch a field; the drawn params and the ring's box."""
    short = [i for i, b in enumerate(field_boxes) if b[2] - b[0] < 60 * px_mm and b[3] - b[1] < 8 * px_mm]
    if not short:
        return None
    target = field_boxes[short[int(rng.integers(len(short)))]]
    width = max(int(px_mm * 0.4), 2)
    points = _ring_points(target, 2.0 * px_mm, rng)
    guard = [_grow(b, width + FIELD_MARGIN_MM * px_mm) for b in field_boxes if b is not target]
    guard.append(_grow(target, width))
    h, w = page.shape[:2]
    if not all(0 <= x < w and 0 <= y < h for x, y in points):
        return None
    if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for x, y in points for b in guard):
        return None
    layer = Image.new("L", (w, h), 0)
    ImageDraw.Draw(layer).line(points, fill=255, width=width, joint="curve")
    color = str(rng.choice(list(PEN_RGB), p=[0.6, 0.3, 0.1]))
    _multiply(page, np.asarray(layer, np.float32) / 255.0 * 0.9, PEN_RGB[color], (0, 0))
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return {"type": "ring", "color": color}, (min(xs) - width, min(ys) - width, max(xs) + width, max(ys) + width)


def _watermark(page: np.ndarray, rng: np.random.Generator) -> dict:
    h, w = page.shape[:2]
    word = str(rng.choice(WATERMARK_WORDS))
    font = ImageFont.truetype(str(rng.choice(STAMP_FONTS)), 100)
    scale = w * rng.uniform(0.55, 0.85) / font.getlength(word)
    font = ImageFont.truetype(font.path, max(int(100 * scale), 12))
    bbox = font.getbbox(word)
    layer = Image.new("L", (bbox[2] + 20, bbox[3] + 20), 0)
    ImageDraw.Draw(layer).text((10, 10), word, fill=255, font=font)
    angle = float(rng.choice([0.0, rng.uniform(25, 50)]))
    alpha = _rotated_alpha(layer, angle)[:h, :w] * float(rng.uniform(0.06, 0.12))
    at = ((w - alpha.shape[1]) // 2, int(rng.uniform(0.25, 0.6) * (h - alpha.shape[0])))
    gray = int(rng.integers(90, 160))
    _multiply(page, alpha, (gray, gray, gray), at)
    return {"type": "watermark", "word": word, "angle": round(angle, 1)}


def apply_overlays(
    image: Image.Image,
    channel: str,
    ticket: bool,
    field_boxes: list[Box],
    px_mm: float,
    issue: dt.date,
    rng: np.random.Generator,
) -> tuple[Image.Image, list[dict]]:
    """``image`` with the overlays drawn for this sample, and their params; ``field_boxes`` are the label fields'
    pixel boxes (``visibility.check_fields``) and ``px_mm`` the page's pixels per millimetre."""
    kind = "ticket" if ticket else "invoice"
    paper = channel in ("scan", "photo")
    wants = {
        "stamp": paper and rng.random() < probability(f"overlay_stamp_{kind}"),
        "handwriting": paper and rng.random() < probability(f"overlay_handwriting_{kind}"),
        "watermark": not ticket and rng.random() < probability("overlay_watermark"),
    }
    if not any(wants.values()):
        return image, []
    page = np.array(image.convert("RGB"))
    blocked = [_grow(b, FIELD_MARGIN_MM * px_mm) for b in field_boxes]
    size = (page.shape[1], page.shape[0])
    drawn = []
    if wants["watermark"]:
        drawn.append(_watermark(page, rng))
    marks = []
    if wants["stamp"]:
        marks.append(_stamp(rng, px_mm, issue))
    if wants["handwriting"]:
        for _ in range(int(rng.choice([1, 2, 3], p=[0.6, 0.3, 0.1]))):
            pick = rng.random()
            if pick < 0.5:
                marks.append(_handwriting(rng, px_mm, issue))
            elif pick < 0.75:
                marks.append(_check_mark(rng, px_mm))
            else:
                ring = _ring(page, field_boxes, rng, px_mm)
                if ring is not None:
                    drawn.append(ring[0])
                    blocked.append(ring[1])
    for alpha, params in marks:
        at = _place((alpha.shape[1], alpha.shape[0]), size, blocked, rng)
        if at is None:
            continue
        ink = INK_RGB[params["color"]] if params["type"] == "stamp" else PEN_RGB[params["color"]]
        _multiply(page, alpha, ink, at)
        blocked.append((at[0], at[1], at[0] + alpha.shape[1], at[1] + alpha.shape[0]))
        drawn.append(params)
    return Image.fromarray(page), drawn
