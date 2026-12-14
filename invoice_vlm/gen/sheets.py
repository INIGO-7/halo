"""Several papers on one scan: a ticket laid on an A4 scanner bed, sometimes beside the separate card-payment
voucher of the same purchase. The voucher repeats only what the ticket prints (merchant, date, amount), so the
label still describes the one document in the image."""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from invoice_vlm.gen.distributions import probability
from invoice_vlm.gen.overlays import font_file
from invoice_vlm.gen.semantic import Document

Box = tuple[float, float, float, float]

A4_MM = (210, 297)
SHEET_MARGIN_MM = 8
VOUCHER_WIDTH_MM = 58
VOUCHER_FONTS = tuple(font_file(p) for p in ("DejaVu Sans Mono", "Liberation Mono"))
PAPER_RGB = (250, 249, 245)


def _voucher(rng: np.random.Generator, px_mm: float, purchase: dict) -> Image.Image:
    """A card-payment voucher slip for ``purchase`` (keys merchant, date, time, last4, authorization, amount)."""
    font_px = max(int(px_mm * rng.uniform(2.6, 3.2)), 9)
    font = ImageFont.truetype(str(rng.choice(VOUCHER_FONTS)), font_px)
    cols = int(VOUCHER_WIDTH_MM * px_mm * 0.9 // font.getlength("0"))
    title = str(rng.choice(["PAGO CON TARJETA", "COMPROBANTE DE VENTA", "VENTA", "OPERACION TARJETA"]))
    rows = [
        title.center(cols),
        purchase["merchant"][:cols].center(cols),
        "",
        f"TPV {rng.integers(10**7, 10**8)}".ljust(cols),
        f"FECHA {purchase['date']}".ljust(cols - 11) + f"HORA {purchase['time']}",
        f"**** **** **** {purchase['last4']}",
        f"AUT. {purchase['authorization']}",
        str(rng.choice(["CONTACTLESS", "CHIP", "CONTACTLESS", "LECTURA BANDA"])),
        "",
        f"IMPORTE {purchase['amount']} EUR".rjust(cols),
        "",
        str(rng.choice(["COPIA CLIENTE", "COPIA PARA EL CLIENTE", "*** COPIA TITULAR ***"])).center(cols),
        str(rng.choice(["GRACIAS", "", "CONSERVE ESTE JUSTIFICANTE"])).center(cols),
    ]
    line_h = int(font_px * 1.3)
    w, h = int(VOUCHER_WIDTH_MM * px_mm), line_h * len(rows) + int(10 * px_mm)
    slip = Image.new("RGB", (w, h), PAPER_RGB)
    draw = ImageDraw.Draw(slip)
    x0 = (w - font.getlength("0") * cols) / 2
    for i, row in enumerate(rows):
        draw.text((x0, 5 * px_mm + i * line_h), row, fill=(40, 40, 45), font=font)
    return slip


def _outline(sheet: Image.Image, box: tuple[int, int, int, int]) -> None:
    """The faint edge a scanner lid's shadow draws around a small paper."""
    ImageDraw.Draw(sheet).rectangle(box, outline=(200, 200, 198), width=1)


def place_on_sheet(
    image: Image.Image, keep_box: Box, px_mm: float, purchase: dict | None, rng: np.random.Generator
) -> tuple[Image.Image, Box, dict | None]:
    """``image`` (a ticket) on an A4 sheet, with ``purchase``'s voucher beside it when given and drawn, the shifted
    ``keep_box`` and the drawn params; unchanged with None when the draw says no or the ticket does not fit."""
    if rng.random() >= probability("ticket_on_sheet"):
        return image, keep_box, None
    sw, sh = int(A4_MM[0] * px_mm), int(A4_MM[1] * px_mm)
    margin = int(SHEET_MARGIN_MM * px_mm)
    voucher = None
    if purchase is not None and rng.random() < probability("voucher_beside_ticket"):
        voucher = _voucher(rng, px_mm, purchase)
    used_w = image.width + (voucher.width + margin if voucher is not None else 0)
    if used_w > sw - 2 * margin or image.height > sh - 2 * margin:
        return image, keep_box, None
    sheet = Image.new("RGB", (sw, sh), "white")
    x = int(rng.integers(margin, sw - margin - used_w + 1))
    y = int(rng.integers(margin, max(sh - margin - image.height, margin) + 1))
    ticket = Image.fromarray(np.minimum(np.asarray(image.convert("RGB")), PAPER_RGB).astype(np.uint8))
    sheet.paste(ticket, (x, y))
    _outline(sheet, (x - 1, y - 1, x + image.width, y + image.height))
    params = {"sheet": "a4", "voucher": voucher is not None}
    if voucher is not None:
        left = bool(rng.random() < 0.4)
        vx = (
            x - margin // 2 - voucher.width
            if left and x - margin // 2 - voucher.width >= 0
            else x + image.width + margin // 2
        )
        vx = min(vx, sw - voucher.width)
        vy = int(np.clip(y + rng.integers(-margin, margin + 1), 0, sh - voucher.height))
        sheet.paste(voucher, (vx, vy))
        _outline(sheet, (vx - 1, vy - 1, vx + voucher.width, vy + voucher.height))
    shifted = (keep_box[0] + x, keep_box[1] + y, keep_box[2] + x, keep_box[3] + y)
    return sheet, shifted, params


def purchase_of(doc: Document) -> dict | None:
    """The voucher fields of a card-paid document, or None when it was not paid by card."""
    if "Tarjeta" not in doc.payment_method:
        return None
    codes = doc.extra["codes"]
    return {
        "merchant": (doc.supplier.brand or doc.supplier.name).upper(),
        "date": doc.issue_date.strftime("%d/%m/%y"),
        "time": codes["time"],
        "last4": codes["card_last4"],
        "authorization": codes["authorization"],
        "amount": f"{doc.totals.total:.2f}".replace(".", ","),
    }
