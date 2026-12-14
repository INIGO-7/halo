"""Render-and-degradation layer: how a page reaches the model. ``digital`` is the clean raster, ``scan`` adds scanner
artefacts, ``photo`` puts the page on a background under a phone camera's geometry and light. Every draw comes from
the render seed's generator and is returned with the image. A ``hard`` draw adds low effective resolution,
aggressive JPEG, faded thermal ink, strong shadows and perspective, and crops into the page, all bounded by the
label fields: no crop reaches the box holding them and no downscale shrinks their characters below
``MIN_CHAR_PX``."""

import io

import cv2
import numpy as np
from PIL import Image

from invoice_vlm.gen.distributions import probability

CHANNELS = ("digital", "scan", "photo")
DIGITAL_DPI = (150, 200)  # PDFs rasterized as real documents reach the model: a median near 2.2 MP
SCAN_DPI = {100: 0.1, 150: 0.25, 200: 0.45, 300: 0.2}  # real scans: median 200 dpi, a tenth near 72
PHOTO_DPI = (150, 200)
PHOTO_TICKET_DPI = (250, 300)  # a till roll fills less of a 1,080 px phone frame, so it is printed finer
PHOTO_WIDTH = (900, 1600)  # short side of a phone photo not sent at the messaging apps' 1,080 px
MESSAGING_WIDTH = 1080
SATURATED_WHITE = 254.5
PHOTO_ASPECTS = {16 / 9: 0.75, 4 / 3: 0.2, 3 / 2: 0.05}  # real phone photos: about 7 in 10 are exactly 9:16
PHOTO_FILL = (0.8, 0.97)  # share of the frame's height or width the page spans, as in real phone photos
PHOTO_GAIN = (0.75, 0.9)  # camera exposure: real photographed paper sits near 185-210, not at white
INK_THRESHOLD = 245
MIN_CHAR_PX = 13  # loose glyph box height (about 1.2 em) the label fields keep after any downscale
NORMAL_MIN_CHAR_PX = 15
FURNITURE_RGB = (
    (190, 150, 105), (225, 225, 220), (150, 150, 148), (205, 190, 165), (215, 212, 205), (180, 176, 170),
    (160, 120, 80), (175, 185, 195),
)  # fmt: skip
MIN_DOWNSCALE = 0.35
INK_KNEE = (150, 190)  # luminance below which template greys are pressed toward black
INK_GAMMA = (2.0, 3.2)
CROP_GUARD_PX = 4

Box = tuple[float, float, float, float]


def draw_dpi(channel: str, rng: np.random.Generator, narrow: bool = False) -> int:
    if channel == "scan":
        values = list(SCAN_DPI)
        return int(rng.choice(values, p=[SCAN_DPI[v] for v in values]))
    lo, hi = DIGITAL_DPI if channel == "digital" else (PHOTO_TICKET_DPI if narrow else PHOTO_DPI)
    return int(rng.integers(lo, hi + 1))


def _content_box(gray: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(gray < INK_THRESHOLD)
    if len(xs) == 0:
        return 0, 0, gray.shape[1], gray.shape[0]
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _transform_box(box: Box, m: np.ndarray) -> Box:
    """Bounding box of ``box`` under a 2x3 affine or 3x3 perspective matrix."""
    x0, y0, x1, y1 = box
    corners = np.float32([[[x0, y0]], [[x1, y0]], [[x1, y1]], [[x0, y1]]])
    out = cv2.transform(corners, m) if m.shape == (2, 3) else cv2.perspectiveTransform(corners, m)
    out = out.reshape(-1, 2)[:, :2]
    return float(out[:, 0].min()), float(out[:, 1].min()), float(out[:, 0].max()), float(out[:, 1].max())


def _crop_around(img: np.ndarray, box: Box, rng: np.random.Generator, reach: float) -> tuple[np.ndarray, list[int]]:
    """Crop each side by up to ``reach`` of its distance to ``box`` (kept whole, plus a guard)."""
    h, w = img.shape[:2]
    x0, y0 = max(int(box[0]) - CROP_GUARD_PX, 0), max(int(box[1]) - CROP_GUARD_PX, 0)
    x1, y1 = min(int(np.ceil(box[2])) + CROP_GUARD_PX, w), min(int(np.ceil(box[3])) + CROP_GUARD_PX, h)
    left, top = int(rng.uniform(0, reach) * x0), int(rng.uniform(0, reach) * y0)
    right, bottom = w - int(rng.uniform(0, reach) * (w - x1)), h - int(rng.uniform(0, reach) * (h - y1))
    return img[top:bottom, left:right], [left, top, right, bottom]


def _grow_to_aspect(box: list[int], shape: tuple, aspect: float) -> list[int]:
    """``box`` (left, top, right, bottom) grown inside an image of ``shape`` toward height/width ``aspect``."""
    left, top, right, bottom = box
    h, w = shape[:2]
    if bottom - top < (right - left) * aspect:
        need = min(round((right - left) * aspect), h)
        top = max(0, top - (need - (bottom - top)) // 2)
        bottom = min(h, top + need)
        top = max(0, bottom - need)
    else:
        need = min(round((bottom - top) / aspect), w)
        left = max(0, left - (need - (right - left)) // 2)
        right = min(w, left + need)
        left = max(0, right - need)
    return [left, top, right, bottom]


def _downscale(img: np.ndarray, factor: float) -> np.ndarray:
    if factor >= 1:
        return img
    size = (max(int(img.shape[1] * factor), 1), max(int(img.shape[0] * factor), 1))
    return cv2.resize(img, size, interpolation=cv2.INTER_AREA)


def _hard_downscale(rng: np.random.Generator, min_char_px: float, hi: float) -> float:
    """A downscale factor below ``hi`` that keeps the label's smallest characters at ``MIN_CHAR_PX`` or more."""
    floor = max(MIN_DOWNSCALE, MIN_CHAR_PX / min_char_px)
    return float(rng.uniform(floor, hi)) if floor < hi else 1.0


def _fade(img: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, list[float]]:
    """Faded thermal print: ink kept at a fraction that drifts between two ends along the paper."""
    a, b = (float(v) for v in rng.uniform(0.4, 0.85, 2))
    along = np.linspace(a, b, img.shape[0], dtype=np.float32)[:, None, None]
    return 255 - (255 - img) * along, [round(a, 3), round(b, 3)]


def _darken_ink(rgb: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, dict]:
    """Printed ink: real body text is near black where the templates use greys. Pixels darker than a knee keep their
    hue and have their luminance pressed toward black; paper and light fills stay as they are."""
    knee, gamma = float(rng.uniform(*INK_KNEE)), float(rng.uniform(*INK_GAMMA))
    img = rgb.astype(np.float32)
    lum = np.maximum(img @ np.float32([0.299, 0.587, 0.114]), 1.0)
    gain = np.where(lum < knee, (lum / knee) ** (gamma - 1), 1.0).astype(np.float32)
    return np.clip(img * gain[:, :, None], 0, 255).astype(np.uint8), {
        "ink_knee": round(knee, 1),
        "ink_gamma": round(gamma, 2),
    }


def _encode(img: np.ndarray, fmt: str, quality: int | None) -> bytes:
    pil = Image.fromarray(img)
    buf = io.BytesIO()
    if fmt == "png":
        pil.save(buf, format="PNG", optimize=False, compress_level=6)
    else:
        pil.save(buf, format="JPEG", quality=quality, subsampling=2 if quality < 85 else 0)
    return buf.getvalue()


def _specks(img: np.ndarray, rng: np.random.Generator, density: float) -> int:
    """Scatter dust and toner specks (1-2 px dots) in place; returns how many."""
    h, w = img.shape[:2]
    count = int(h * w * density)
    for x, y, r, v in zip(
        rng.integers(0, w, count),
        rng.integers(0, h, count),
        rng.integers(0, 2, count),
        rng.integers(20, 140, count),
        strict=True,
    ):
        cv2.circle(img, (int(x), int(y)), int(r), (int(v),) * 3, -1)
    return count


def _scan(
    rgb: np.ndarray, rng: np.random.Generator, hard: bool, ticket: bool, keep: Box, min_char_px: float
) -> tuple[np.ndarray, dict]:
    p: dict = {}
    img = rgb.astype(np.float32)
    h, w = img.shape[:2]
    if hard and ticket:
        img, p["fade"] = _fade(img, rng)
    if rng.random() < 0.5:
        p["bleed_alpha"] = round(float(rng.uniform(0.03, 0.12)), 3)
        back = cv2.GaussianBlur(np.ascontiguousarray(img[:, ::-1]), (0, 0), 2.0)
        img = img * (1 - p["bleed_alpha"]) + np.minimum(img, back) * p["bleed_alpha"]
    p["binarized"] = bool(rng.random() < 0.3)
    p["gray"] = bool(p["binarized"] or rng.random() < 0.4)
    if p["gray"]:
        g = cv2.cvtColor(img.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        img = np.repeat(g[:, :, None], 3, axis=2)
    p["levels"] = [round(float(rng.uniform(0, 45)), 1), round(float(rng.uniform(190, 238)), 1)]
    black, white = p["levels"]
    img = (img - black) * (255 / (white - black))
    p["blur_sigma"] = round(float(rng.uniform(0, 0.8 if hard else 0.7)), 2)
    if p["blur_sigma"] > 0.2:
        img = cv2.GaussianBlur(img, (0, 0), p["blur_sigma"])
    p["skew_deg"] = round(float(rng.uniform(-3, 3) if hard else np.clip(rng.normal(0, 0.45), -1.5, 1.5)), 2)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), p["skew_deg"], 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(np.ceil(h * sin + w * cos)), int(np.ceil(h * cos + w * sin))
    m[0, 2] += (nw - w) / 2
    m[1, 2] += (nh - h) / 2
    img = cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))
    keep = _transform_box(keep, m)
    h, w = nh, nw
    p["noise_sigma"] = round(float(rng.uniform(2, 6) if hard else rng.uniform(0, 3)), 2)
    p["paper_saturated"] = bool(rng.random() < probability("scan_saturated_paper"))
    if p["noise_sigma"] > 0.3:
        noise = rng.normal(0, p["noise_sigma"], img.shape[:2])[:, :, None]
        if p["paper_saturated"]:  # paper past the white level stays pure white: noise only on ink and greys
            noise *= img.min(axis=2, keepdims=True) < SATURATED_WHITE
        img = img + noise
    # an RGB scanner leaves a faint colour cast on grey pages too
    p["cast"] = [1.0, round(float(rng.uniform(0.985, 1.005)), 4), round(float(rng.uniform(0.95, 0.995)), 4)]
    img = np.clip(img * np.array(p["cast"], np.float32), 0, 255).astype(np.uint8)
    p["specks"] = _specks(img, rng, rng.uniform(2e-6, 4e-5 if hard else 2e-5))
    if p["binarized"]:
        g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        _, g = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        img = np.repeat(g[:, :, None], 3, axis=2)
    if hard:
        img, p["crop_px"] = _crop_around(img, keep, rng, 0.9)
        p["downscale"] = round(_hard_downscale(rng, min_char_px, 0.8), 3)
        img = _downscale(img, p["downscale"])
    elif rng.random() < 0.5:
        x0, y0, x1, y1 = _content_box(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY))
        sides = {
            "left": int(rng.uniform(0, 0.8) * x0),
            "top": int(rng.uniform(0, 0.8) * y0),
            "right": int(rng.uniform(0, 0.8) * (w - x1)),
            "bottom": int(rng.uniform(0, 0.8) * (h - y1)),
        }
        shade = int(rng.integers(20, 90))
        img[:, : sides["left"]] = shade
        img[: sides["top"], :] = shade
        img[:, w - sides["right"] :] = shade
        img[h - sides["bottom"] :, :] = shade
        p["borders_px"] = sides
    p["jpeg_quality"] = int(rng.integers(25, 46) if hard else rng.integers(45, 86))
    return img, p


def _background(h: int, w: int, rng: np.random.Generator) -> tuple[np.ndarray, str]:
    """A tabletop: a furniture colour with low-frequency texture, wood-like streaks or a soft gradient."""
    base = np.array(FURNITURE_RGB[int(rng.integers(len(FURNITURE_RGB)))], np.float32) * rng.uniform(0.85, 1.1)
    kind = str(rng.choice(["plain", "grain", "gradient"], p=[0.35, 0.4, 0.25]))
    small = rng.normal(0, 1, (max(h // 40, 2), max(w // 40, 2))).astype(np.float32)
    texture = cv2.resize(cv2.GaussianBlur(small, (0, 0), 1.5), (w, h), interpolation=cv2.INTER_CUBIC)
    shade = 1 + 0.05 * texture
    if kind == "grain":
        streaks = rng.normal(0, 1, (max(h // 3, 2), max(w // 60, 2))).astype(np.float32)
        streaks = cv2.resize(cv2.GaussianBlur(streaks, (0, 0), 0.8), (w, h), interpolation=cv2.INTER_LINEAR)
        streaks = streaks if rng.random() < 0.5 else cv2.resize(streaks.T, (w, h))
        shade += 0.07 * streaks
    if kind == "gradient":
        shade *= np.linspace(rng.uniform(0.8, 0.95), rng.uniform(1.0, 1.15), h, dtype=np.float32)[:, None]
    bg = base * shade[:, :, None] + rng.normal(0, 2.5, (h, w))[:, :, None]
    return bg, kind


def _elliptic_shadow(h: int, w: int, rng: np.random.Generator) -> np.ndarray:
    """A soft elliptical shadow (a phone or hand over the page), 0..1."""
    shadow = np.zeros((h, w), np.float32)
    centre = (int(rng.uniform(-0.1, 1.1) * w), int(rng.uniform(-0.1, 1.1) * h))
    axes = (int(rng.uniform(0.2, 0.6) * w), int(rng.uniform(0.15, 0.5) * h))
    cv2.ellipse(shadow, centre, axes, float(rng.uniform(0, 180)), 0, 360, 1.0, -1)
    return cv2.GaussianBlur(shadow, (0, 0), max(h, w) * rng.uniform(0.03, 0.08))


def _wrinkles(page: np.ndarray, rng: np.random.Generator, count: int) -> np.ndarray:
    h, w = page.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    shade = np.ones((h, w), np.float32)
    for _ in range(count):
        angle = rng.uniform(0, np.pi)
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        dist = (xx - cx) * np.cos(angle) + (yy - cy) * np.sin(angle)
        u = dist / (rng.uniform(4, 25) * w / 1000)
        shade *= 1 - rng.uniform(0.05, 0.15) * np.exp(-(u**2)) * np.tanh(u)
    return page * shade[:, :, None]


def _photo(
    rgb: np.ndarray, rng: np.random.Generator, hard: bool, ticket: bool, keep: Box, min_char_px: float
) -> tuple[np.ndarray, dict]:
    p: dict = {}
    page = rgb.astype(np.float32)
    h, w = page.shape[:2]
    x0, y0, x1, y1 = _content_box(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    if hard and ticket:
        page, p["fade"] = _fade(page, rng)
    p["wrinkles"] = (
        int(rng.integers(2, 7)) if rng.random() < (probability("photo_wrinkles_ticket") if ticket else 0.15) else 0
    )
    if p["wrinkles"]:
        page = _wrinkles(page, rng, p["wrinkles"])
    warmth = rng.uniform(0.95, 1.0)
    p["paper_tint"] = [
        round(float(v), 3) for v in (warmth, warmth * rng.uniform(0.97, 1.0), warmth * rng.uniform(0.94, 1.0))
    ]
    page *= np.array(p["paper_tint"], np.float32)

    jitter = rng.uniform(0.02, 0.05) if hard else rng.uniform(0.0, 0.015)
    p["perspective_jitter"] = round(float(jitter), 3)
    p["tilt_deg"] = round(float(np.clip(rng.normal(0, 0.7 if hard else 0.4), -2.0, 2.0)), 2)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    tilt = cv2.getRotationMatrix2D((w / 2, h / 2), p["tilt_deg"], 1.0)
    dst = cv2.transform(src[:, None, :], tilt).reshape(-1, 2)
    dst = dst + rng.uniform(-jitter, jitter, (4, 2)).astype(np.float32) * np.float32([w, h])
    dst -= dst.min(axis=0)
    bw, bh = (float(v) for v in dst.max(axis=0))
    aspects = list(PHOTO_ASPECTS)
    aspect = float(rng.choice(aspects, p=[PHOTO_ASPECTS[a] for a in aspects]))
    fill = rng.uniform(*PHOTO_FILL)
    if bh / bw > aspect:
        ch = int(bh / fill)
        cw = max(int(ch / aspect), int(bw / fill))
    else:
        cw = int(bw / fill)
        ch = max(int(cw * aspect), int(bh / fill))
    dst = dst + np.float32([rng.uniform(0.2, 0.8) * (cw - bw), rng.uniform(0.3, 0.7) * (ch - bh)])
    p["rotate_90"] = int(rng.choice([0, 1, 2, 3], p=[0.96, 0.015, 0.01, 0.015]))  # most phone photos are upright
    floor_px = MIN_CHAR_PX if hard else NORMAL_MIN_CHAR_PX
    floor = floor_px / min_char_px
    short = MESSAGING_WIDTH if rng.random() < probability("photo_messaging_width") else rng.uniform(*PHOTO_WIDTH)
    scale = min(1.0, max(short / min(cw, ch), floor))
    p["camera_scale"] = round(float(scale), 4)
    dst *= scale
    cw, ch = int(cw * scale), int(ch * scale)
    bg, p["background"] = _background(ch, cw, rng)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(page, m, (cw, ch), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.ones((h, w), np.float32), m, (cw, ch), flags=cv2.INTER_LINEAR)[:, :, None]
    img = warped * mask + bg * (1 - mask)

    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    gx, gy = rng.uniform(-1, 1, 2)
    slope, falloff = (0.12, 0.15) if hard else (0.03, 0.06)
    light = 1 + slope * (gx * (xx / cw - 0.5) + gy * (yy / ch - 0.5)) * 2
    lx, ly = rng.uniform(0, cw), rng.uniform(0, ch)
    light *= 1.03 - falloff * np.sqrt(((xx - lx) / cw) ** 2 + ((yy - ly) / ch) ** 2)
    p["light_strength"] = round(float(np.ptp(light)), 3)
    p["gain"] = round(float(rng.uniform(*PHOTO_GAIN)), 3)
    img *= light[:, :, None] * p["gain"]
    if hard or rng.random() < 0.25:
        shadow = _elliptic_shadow(ch, cw, rng)
        p["shadow_strength"] = round(float(rng.uniform(0.25, 0.45) if hard else rng.uniform(0.1, 0.25)), 3)
        img *= 1 - p["shadow_strength"] * shadow[:, :, None]
    # a phone's processing leaves every photo slightly soft and denoised
    p["blur_sigma"] = round(float(rng.uniform(0.4, 1.1) if hard else rng.uniform(0.3, 0.6)), 2)
    img = cv2.GaussianBlur(img, (0, 0), p["blur_sigma"])
    p["noise_sigma"] = round(float(rng.uniform(1, 2.5) if hard else rng.uniform(0.5, 1.5)), 2)
    img = np.clip(img + rng.normal(0, p["noise_sigma"], img.shape[:2])[:, :, None], 0, 255).astype(np.uint8)

    # a hard photo is cropped into the page; a normal one keeps most of the phone's frame, as sent
    _, crop = _crop_around(img, _transform_box(keep if hard else (x0, y0, x1, y1), m), rng, 1.0 if hard else 0.05)
    p["crop_px"] = _grow_to_aspect(crop, img.shape, aspect)  # the phone's frame keeps its proportions
    img = img[p["crop_px"][1] : p["crop_px"][3], p["crop_px"][0] : p["crop_px"][2]]
    page_x0, page_y0, page_x1, page_y1 = _transform_box((0, 0, w, h), m)
    left, top, right, bottom = p["crop_px"]
    seen_w = max(min(page_x1, right) - max(page_x0, left), 0) / (right - left)
    seen_h = max(min(page_y1, bottom) - max(page_y0, top), 0) / (bottom - top)
    p["frame_fill"] = round(max(seen_w, seen_h), 3)  # the larger of the page's shares of the frame width and height
    if p["rotate_90"]:
        img = np.ascontiguousarray(np.rot90(img, p["rotate_90"]))
    extra = _hard_downscale(rng, min_char_px * scale, 0.75) if hard else 1.0
    img = _downscale(img, extra)
    # the phone hands over its own frame size whatever the crop and effective resolution; never below the label floor
    fh, fw = img.shape[:2]
    final = max(short / min(fh, fw), floor_px / (min_char_px * scale * extra))
    size = (max(round(fw * final), 1), max(round(fh * final), 1))
    if size != (fw, fh):
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA if final < 1 else cv2.INTER_LINEAR)
    p["downscale"] = round(scale * extra * final, 3)
    p["resolution_scale"] = round(scale * extra, 3)  # an upscale to the frame size adds no detail
    p["jpeg_quality"] = int(rng.integers(55, 81) if hard else rng.integers(60, 89))
    return img, p


def degrade(
    image: Image.Image,
    channel: str,
    rng: np.random.Generator,
    ticket: bool,
    keep_box: Box,
    min_char_px: float,
    hard_share: float,
) -> tuple[bytes, str, dict]:
    """Encoded image bytes, their extension and the drawn degradation parameters for one channel, with the encoded
    image's ``output_size`` (width, height); ``keep_box`` and ``min_char_px`` locate the label fields on ``image``
    (``visibility.check_fields``)."""
    rgb, ink = _darken_ink(np.asarray(image.convert("RGB")), rng)
    if channel == "digital":
        return _encode(rgb, "png", None), "png", {**ink, "output_size": [rgb.shape[1], rgb.shape[0]]}
    if channel not in ("scan", "photo"):
        raise ValueError(f"Unknown channel {channel!r}; choose one of {CHANNELS}")
    hard = bool(rng.random() < hard_share)
    apply = _scan if channel == "scan" else _photo
    img, params = apply(rgb, rng, hard, ticket, keep_box, min_char_px)
    params.update(ink, severity="hard" if hard else "normal")
    params["output_size"] = [img.shape[1], img.shape[0]]
    return _encode(img, "jpeg", params["jpeg_quality"]), "jpg", params
