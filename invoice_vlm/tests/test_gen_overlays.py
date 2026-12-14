"""Stamps and handwriting never mark a label field's box, and overlays only reach the channels they belong to."""

import datetime as dt

import numpy as np
import pytest
from PIL import Image

from invoice_vlm.gen import distributions
from invoice_vlm.gen.distributions import Profile
from invoice_vlm.gen.overlays import apply_overlays

PX_MM = 4.0


@pytest.fixture
def every_paper_mark():
    marks = {k: 1.0 for k in distributions.PROBABILITIES if k.startswith("overlay_")}
    marks["overlay_watermark"] = 0.0
    distributions.use_profile(Profile(probabilities=marks))
    yield
    distributions.use_profile(Profile())


def _fields(rng: np.random.Generator, w: int, h: int) -> list[tuple[float, float, float, float]]:
    boxes = []
    for _ in range(int(rng.integers(5, 25))):
        x0, y0 = rng.uniform(0, w - 120), rng.uniform(0, h - 30)
        boxes.append((x0, y0, x0 + rng.uniform(20, 120), y0 + rng.uniform(10, 30)))
    return boxes


@pytest.mark.parametrize("seed", range(60))
@pytest.mark.parametrize("channel", ["scan", "photo"])
def test_marks_leave_field_boxes_untouched(every_paper_mark, seed, channel):
    rng = np.random.default_rng(seed)
    w, h = 840, 1188
    fields = _fields(rng, w, h)
    page = Image.new("RGB", (w, h), "white")
    out, drawn = apply_overlays(page, channel, seed % 4 == 0, fields, PX_MM, dt.date(2025, 3, 1), rng)
    pixels = np.asarray(out)
    for x0, y0, x1, y1 in fields:
        assert (pixels[int(y0) : int(np.ceil(y1)), int(x0) : int(np.ceil(x1))] == 255).all(), drawn
    assert drawn and (pixels < 255).any()


def test_digital_pages_get_no_paper_marks(every_paper_mark):
    page = Image.new("RGB", (840, 1188), "white")
    out, drawn = apply_overlays(page, "digital", False, [], PX_MM, dt.date(2025, 3, 1), np.random.default_rng(0))
    assert drawn == [] and out is page
