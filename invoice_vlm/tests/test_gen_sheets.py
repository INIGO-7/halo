"""A ticket laid on an A4 sheet keeps its label fields' pixels where the shifted keep box says."""

import numpy as np
import pytest
from PIL import Image

from invoice_vlm.gen import distributions
from invoice_vlm.gen.distributions import Profile
from invoice_vlm.gen.sheets import place_on_sheet

PX_MM = 4.0
PURCHASE = {
    "merchant": "BAR",
    "date": "01/03/25",
    "time": "10:00",
    "last4": "1234",
    "authorization": "000001",
    "amount": "9,99",
}


@pytest.fixture
def always_on_sheet():
    distributions.use_profile(Profile(probabilities={"ticket_on_sheet": 1.0, "voucher_beside_ticket": 1.0}))
    yield
    distributions.use_profile(Profile())


@pytest.mark.parametrize("seed", range(40))
def test_keep_box_follows_the_ticket(always_on_sheet, seed):
    rng = np.random.default_rng(seed)
    w, h = int(80 * PX_MM), int(rng.uniform(80, 250) * PX_MM)
    ticket = np.full((h, w, 3), 255, np.uint8)
    box = (20.0, 30.0, w - 20.0, h - 30.0)
    ticket[30 : h - 30, 20 : w - 20] = rng.integers(0, 200, (h - 60, w - 40, 3))
    sheet, moved, params = place_on_sheet(Image.fromarray(ticket), box, PX_MM, PURCHASE, rng)
    assert params == {"sheet": "a4", "voucher": True}
    assert sheet.size == (int(210 * PX_MM), int(297 * PX_MM))
    x0, y0, x1, y1 = (int(v) for v in moved)
    assert (np.asarray(sheet)[y0:y1, x0:x1] == ticket[30 : h - 30, 20 : w - 20]).all()


def test_a_ticket_longer_than_the_sheet_stays_alone(always_on_sheet):
    tall = Image.new("RGB", (int(80 * PX_MM), int(400 * PX_MM)), "white")
    out, box, params = place_on_sheet(tall, (0, 0, 10, 10), PX_MM, None, np.random.default_rng(0))
    assert out is tall and box == (0, 0, 10, 10) and params is None
