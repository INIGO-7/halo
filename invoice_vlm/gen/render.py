"""HTML -> PDF in headless Chromium (Playwright), then PDF -> page image and page text with pdfium."""

import os
import shutil
from dataclasses import dataclass

import pypdfium2
from PIL import Image
from playwright.sync_api import sync_playwright

CSS_PX_PER_MM = 96 / 25.4
LINE_END_HYPHEN = "\ufffe"  # pdfium's mark for a hyphen the line broke after
CHROME_CANDIDATES = ("google-chrome", "chromium", "chromium-browser")


@dataclass(frozen=True)
class RenderedPage:
    """The first page's image and visible text; ``char_boxes[i]`` is the pixel box (x0, y0, x1, y1) of ``text[i]``,
    or ``None`` for a separator the text reconstruction inserted, and ``glyph_heights[i]`` the height in pixels of
    its inked glyph (``None`` likewise)."""

    image: Image.Image
    text: str
    char_boxes: tuple[tuple[float, float, float, float] | None, ...]
    n_pages: int
    glyph_heights: tuple[float | None, ...]


def _chrome_executable() -> str | None:
    """A system Chrome/Chromium (``INVOICE_GEN_CHROME`` overrides); ``None`` lets Playwright use its own build."""
    override = os.environ.get("INVOICE_GEN_CHROME")
    if override:
        return override
    return next((path for name in CHROME_CANDIDATES if (path := shutil.which(name))), None)


class ChromiumRenderer:
    """One browser and page per process, reused across documents."""

    def __init__(self) -> None:
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(executable_path=_chrome_executable())
        self._page = self._browser.new_page()
        self._page.emulate_media(media="print")

    def pdf(self, html: str, fit_width_mm: float | None) -> bytes:
        """An A4 page, or with ``fit_width_mm`` one page that wide and as tall as its content (tickets, and
        multi-page invoices rendered as a single tall image)."""
        if fit_width_mm is None:
            self._page.set_viewport_size({"width": 794, "height": 1123})
            self._page.set_content(html, wait_until="load")
            return self._page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
        width_px = round(fit_width_mm * CSS_PX_PER_MM)
        self._page.set_viewport_size({"width": width_px, "height": 600})
        self._page.set_content(html, wait_until="load")
        height_px = self._page.evaluate("Math.ceil(document.documentElement.getBoundingClientRect().height)") + 8
        return self._page.pdf(width=f"{width_px}px", height=f"{height_px}px", print_background=True)

    def close(self) -> None:
        self._browser.close()
        self._playwright.stop()


def _visible_text(textpage: pypdfium2.PdfTextPage) -> tuple[str, list, list]:
    """The page's characters in content order, with a space wherever two neighbours on a line stand visibly apart and
    a newline wherever the baseline moves (pdfium's own text glues adjacent table cells and drops wrap spaces), each
    character's loose box and its inked glyph's height, in PDF points (``None`` for an inserted separator)."""
    out: list[str] = []
    boxes: list = []
    heights: list = []
    prev = None
    joined = False
    for i in range(textpage.count_chars()):
        ch = textpage.get_text_range(i, 1)
        if not ch or ch in "\r\n":
            continue
        left, bottom, right, top = textpage.get_charbox(i, loose=True)
        _, ink_bottom, _, ink_top = textpage.get_charbox(i, loose=False)
        if ch == LINE_END_HYPHEN:
            out.append("-")
            boxes.append((left, bottom, right, top))
            heights.append(ink_top - ink_bottom)
            joined, prev = True, (left, bottom, right, top)
            continue
        if joined:
            joined = False
        elif prev is not None:
            p_left, p_bottom, p_right, p_top = prev
            height = max(top - bottom, p_top - p_bottom, 1.0)
            if abs(bottom - p_bottom) > 0.5 * height or left < p_left - height:
                out.append("\n")
                boxes.append(None)
                heights.append(None)
            elif left - p_right > 0.25 * height:
                out.append(" ")
                boxes.append(None)
                heights.append(None)
        out.append(ch)
        boxes.append((left, bottom, right, top))
        heights.append(ink_top - ink_bottom)
        if not ch.isspace():
            prev = (left, bottom, right, top)
    return "".join(out), boxes, heights


def rasterize(pdf: bytes, dpi: int) -> RenderedPage:
    """First page at ``dpi`` as RGB, with its visible text, each character's pixel box and the PDF's page count."""
    doc = pypdfium2.PdfDocument(pdf)
    try:
        page = doc[0]
        scale = dpi / 72
        image = page.render(scale=scale).to_pil().convert("RGB")
        text, boxes, heights = _visible_text(page.get_textpage())
        height = page.get_height()
        pixel_boxes = tuple(
            None if b is None else (b[0] * scale, (height - b[3]) * scale, b[2] * scale, (height - b[1]) * scale)
            for b in boxes
        )
        glyph_heights = tuple(None if h is None else h * scale for h in heights)
        return RenderedPage(image, text, pixel_boxes, len(doc), glyph_heights)
    finally:
        doc.close()
