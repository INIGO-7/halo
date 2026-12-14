"""Legibility metric: the model's resize, the key-field capital height and the verdict; plus the realism fixes that
feed it (payment terms that agree with the due date)."""

import random

from faker import Faker

from invoice_vlm.gen import legibility
from invoice_vlm.gen.layout import _coherent_terms
from invoice_vlm.gen.legibility import assess, key_cap_px, model_size
from invoice_vlm.gen.semantic import DEFAULT_DUE_DAYS, DUE_DAYS, sample_document


def test_model_size_keeps_small_images_and_caps_large_ones_at_the_pixel_budget():
    assert model_size(794, 1123) == (800, 1120)
    w, h = model_size(1600, 2263)
    assert w * h <= legibility.MODEL_MAX_PIXELS and w % 32 == 0 and h % 32 == 0
    assert abs(w / h - 1600 / 2263) < 0.03


def test_key_cap_px_takes_the_best_occurrence_of_the_hardest_key_field():
    text = "TOTAL 12,50 B12345678 TOTAL 12,50"
    heights = [10.0] * len(text)
    for i in range(len("TOTAL 12,50 "), len("TOTAL 12,50 B12345678")):
        heights[i] = 6.0  # the tax ID is printed small
    heights[-5:] = [14.0] * 5  # the second total is printed large
    spans = {"total": ((6, 11), (28, 33)), "supplier.tax_id": ((12, 21),)}
    assert key_cap_px(text, tuple(heights), spans) == 6.0
    assert key_cap_px(text, tuple(heights), {"total": spans["total"]}) == 14.0


def test_assess_follows_the_resize_chain_to_model_resolution():
    clean = assess(10.0, "digital", {}, (794, 1123))
    assert not clean["illegible"] and 9.9 < clean["cap_px"] < 10.2
    shrunk = assess(10.0, "photo", {"downscale": 0.25, "camera_scale": 0.25}, (3000, 4000))
    assert shrunk["cap_px"] < legibility.MIN_CAP_PX and shrunk["illegible"]
    blurred = assess(10.0, "scan", {"blur_sigma": 1.5}, (794, 1123))
    assert blurred["illegible"] and blurred["blur_ratio"] == 0.15


def test_blur_and_heavy_jpeg_lower_the_effective_height():
    assert not legibility.is_illegible(4.4, 0.05, 50)
    assert legibility.is_illegible(4.9, 0.12, 31)  # small, blurred and blocky
    assert not legibility.is_illegible(6.3, 0.12, 36)
    assert legibility.is_illegible(8.0, 0.15, 90)  # blur merges small print at any size


def test_payment_terms_name_the_period_the_due_date_implies():
    assert _coherent_terms("Pago a 30 días fecha factura.", 60) == "Pago a 60 días fecha factura."
    assert _coherent_terms("Pago a 60 días fecha factura.", 0) == "Pago al contado."
    assert _coherent_terms("Net 30", 30) == "Net 30"
    assert _coherent_terms("Due on receipt", 45) == "Net 45"
    assert _coherent_terms("Cualquier reclamación deberá formularse en un plazo de 15 días.", 30).endswith("15 días.")


def test_due_date_follows_the_payment_method():
    fake = Faker("es_ES")
    for seed in range(300):
        fake.seed_instance(seed)
        doc = sample_document(random.Random(seed), fake)
        if doc.due_date is None:
            continue
        days = (doc.due_date - doc.issue_date).days
        assert days in DUE_DAYS.get(doc.payment_method, DEFAULT_DUE_DAYS)
