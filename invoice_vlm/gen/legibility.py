"""Legibility of a sample at the resolution the model sees: how tall the capitals and digits of the key label fields
stand once the image is resized to the model's pixel budget, and how much blur they carry relative to that height.
``is_illegible`` turns both and the JPEG quality into an effective height; an illegible sample is replaced in training
and marked in evaluation. The thresholds were set by reading model-resolution crops around each cut."""

import math
import statistics

MODEL_MAX_PIXELS = 1_003_520  # max_pixels of the SFT and serving configs
MODEL_FACTOR = 32  # Qwen3.5 resizes to multiples of patch 16 x merge 2
KEY_FIELDS = ("total", "invoice_number", "supplier.tax_id")
MIN_CAP_PX = 3.8  # effective capital/digit height at model resolution below which key fields stop being readable
MAX_BLUR_RATIO = 0.14  # blur sigma over capital height from which small print merges whatever its size
BLUR_FREE_RATIO = 0.04  # blur below this costs nothing
BLUR_COST = 2.5  # effective height lost per unit of blur ratio past BLUR_FREE_RATIO
LOW_JPEG_QUALITY = 40  # below it, block artefacts take a tenth of the effective height
LOW_JPEG_FACTOR = 0.9


def model_size(width: int, height: int) -> tuple[int, int]:
    """(width, height) after Qwen's smart resize to ``MODEL_MAX_PIXELS`` in multiples of ``MODEL_FACTOR``."""
    w = max(MODEL_FACTOR, round(width / MODEL_FACTOR) * MODEL_FACTOR)
    h = max(MODEL_FACTOR, round(height / MODEL_FACTOR) * MODEL_FACTOR)
    if w * h > MODEL_MAX_PIXELS:
        beta = math.sqrt(width * height / MODEL_MAX_PIXELS)
        w = max(MODEL_FACTOR, math.floor(width / beta / MODEL_FACTOR) * MODEL_FACTOR)
        h = max(MODEL_FACTOR, math.floor(height / beta / MODEL_FACTOR) * MODEL_FACTOR)
    return w, h


def _cap_heights(text: str, glyph_heights: tuple, start: int, end: int) -> list[float]:
    return [
        h for ch, h in zip(text[start:end], glyph_heights[start:end], strict=True)
        if h and (ch.isdigit() or (ch.isupper() and ch not in "QJ"))
    ]  # fmt: skip


def key_cap_px(text: str, glyph_heights: tuple, field_spans: dict) -> float | None:
    """Capital/digit height in page pixels of the hardest key field: each field counts its most legible occurrence
    (the median glyph of that occurrence); with no key field printed (``no_factura``), the page's median capital."""
    per_field = []
    for name in KEY_FIELDS:
        occurrences = [_cap_heights(text, glyph_heights, a, b) for a, b in field_spans.get(name, ())]
        medians = [statistics.median(o) for o in occurrences if o]
        if medians:
            per_field.append(max(medians))
    if per_field:
        return min(per_field)
    page = _cap_heights(text, glyph_heights, 0, len(text))
    return statistics.median(page) if page else None


def effective_cap_px(cap_px: float, blur_ratio: float, jpeg_quality: int | None) -> float:
    """``cap_px`` less what blur and heavy JPEG compression take from it."""
    effective = cap_px * (1 - BLUR_COST * max(blur_ratio - BLUR_FREE_RATIO, 0.0))
    return effective * (LOW_JPEG_FACTOR if jpeg_quality is not None and jpeg_quality < LOW_JPEG_QUALITY else 1.0)


def is_illegible(cap_px: float, blur_ratio: float, jpeg_quality: int | None) -> bool:
    return blur_ratio >= MAX_BLUR_RATIO or effective_cap_px(cap_px, blur_ratio, jpeg_quality) < MIN_CAP_PX


def assess(cap_page_px: float | None, channel: str, degradation: dict, image_size: tuple[int, int]) -> dict:
    """The legibility record of one sample: capital height at output and at model resolution, blur relative to it,
    the JPEG quality and the verdict. ``degradation`` is ``degrade``'s parameters (``camera_scale`` for photos)."""
    if cap_page_px is None:
        return {"cap_px": None, "illegible": False}
    out_scale = 1.0 if channel == "digital" else degradation.get("downscale", 1.0)
    model_w, _ = model_size(*image_size)
    cap_out = cap_page_px * out_scale
    cap_model = min(cap_out * model_w / image_size[0], cap_page_px * degradation.get("resolution_scale", out_scale))
    blur_at = cap_page_px * (degradation.get("camera_scale", 1.0) if channel == "photo" else 1.0)
    sigma = degradation.get("blur_sigma", 0.0)
    blur_ratio = sigma / blur_at if sigma > 0.2 else 0.0
    quality = degradation.get("jpeg_quality")
    return {
        "cap_px": round(cap_model, 2),
        "cap_px_image": round(cap_out, 2),
        "blur_ratio": round(blur_ratio, 3),
        "jpeg_quality": quality,
        "effective_cap_px": round(effective_cap_px(cap_model, blur_ratio, quality), 2),
        "illegible": is_illegible(cap_model, blur_ratio, quality),
    }
