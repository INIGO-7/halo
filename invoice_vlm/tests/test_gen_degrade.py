"""Hard degradation bounds: crops never reach the label fields' box and downscales keep their glyphs legible."""

import numpy as np
import pytest
from PIL import Image

from invoice_vlm.gen.degrade import MIN_CHAR_PX, MIN_DOWNSCALE, _crop_around, _hard_downscale, _transform_box, degrade


@pytest.mark.parametrize("seed", range(50))
def test_crop_keeps_the_field_box(seed):
    rng = np.random.default_rng(seed)
    h, w = 900, 600
    x0, y0 = rng.uniform(0, w - 50), rng.uniform(0, h - 50)
    box = (x0, y0, rng.uniform(x0 + 10, w), rng.uniform(y0 + 10, h))
    img = np.zeros((h, w), np.uint8)
    img[int(box[1]) : int(np.ceil(box[3])), int(box[0]) : int(np.ceil(box[2]))] = 1
    cropped, (left, top, right, bottom) = _crop_around(img, box, rng, 1.0)
    assert cropped.sum() == img.sum()
    assert left <= box[0] and top <= box[1] and right >= box[2] and bottom >= box[3]


@pytest.mark.parametrize("min_char_px", [8.0, 13.0, 15.0, 20.0, 40.0])
def test_hard_downscale_keeps_min_glyph_height(min_char_px):
    rng = np.random.default_rng(0)
    for _ in range(200):
        factor = _hard_downscale(rng, min_char_px, 0.8)
        assert factor == 1.0 or (factor * min_char_px >= MIN_CHAR_PX - 1e-9 and factor >= MIN_DOWNSCALE)


def test_rotation_box_follows_the_page():
    m = np.float32([[0, -1, 100], [1, 0, 0]])  # 90 degrees
    assert _transform_box((10, 20, 30, 40), m) == pytest.approx((60, 10, 80, 30))


@pytest.mark.parametrize("channel", ["scan", "photo"])
@pytest.mark.parametrize("seed", range(6))
def test_hard_scan_and_photo_record_severity_and_bounds(channel, seed):
    page = Image.fromarray(np.full((400, 300, 3), 255, np.uint8))
    _, ext, params = degrade(page, channel, np.random.default_rng(seed), True, (40, 40, 260, 360), 20.0, 1.0)
    assert ext == "jpg" and params["severity"] == "hard"
    assert params["downscale"] * 20.0 >= MIN_CHAR_PX or params["downscale"] == 1.0
