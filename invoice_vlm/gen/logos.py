"""Synthetic company logos: a self-contained inline SVG drawn from a seed and a company name. Its only text is a
monogram or one short word of the name, never the name itself, so a logo adds no copy of a label field."""

import colorsys
import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape

MAX_WORD_CHARS = 10
LEGAL_FORM = re.compile(
    r"[,\s]+(S\.?\s?L\.?\s?N\.?\s?E|S\.?\s?L\.?\s?[ULP]|S\.?\s?L|S\.?\s?A\.?\s?[TU]|S\.?\s?A"
    r"|S\.?\s?Coop|S\.?\s?C\.?\s?P|S\.?\s?Com|S\.?\s?C|C\.?\s?B)\.?$",
    re.IGNORECASE,
)
# fmt: off
STOPWORDS = frozenset((
    "de", "del", "la", "las", "los", "el", "y", "e", "&", "en", "a", "al", "hnos.", "hnos", "hermanos", "hijos",
    "grupo", "e.s.", "bar", "cafetería", "sociedad",
))
# Sector words a wordmark skips when the name has a more distinctive one.
GENERIC_WORDS = frozenset((
    "app", "cloud", "software", "labs", "gestión", "servicio", "estación", "gasolinera", "restaurante", "hotel",
    "hostal", "supermercado", "super", "academia", "escuela", "centro", "asesoría", "gestoría", "despacho",
    "reformas", "construcciones", "distribuciones", "almacenes", "energía", "comercial", "alimentación",
    "inmuebles", "fincas", "abogados", "asesores", "consultores", "formación",
))
# fmt: on
FONTS = (
    "Helvetica, Arial, sans-serif",
    "Georgia, 'Times New Roman', serif",
    "Verdana, sans-serif",
    "'Trebuchet MS', sans-serif",
    "'Arial Narrow', Arial, sans-serif",
    "'Palatino Linotype', Palatino, serif",
)
# Approximate advance widths in em; textLength then pins the drawn width to the estimate.
UPPER_EM = 0.72
LOWER_EM = 0.56


@dataclass(frozen=True)
class _Brand:
    letters: str
    initials: str
    word: str | None
    colors: tuple[str, ...]
    tint: str
    ink: str
    font: str
    weight: str


def _strip_legal_form(name: str) -> str:
    return LEGAL_FORM.sub("", name.strip()).strip(" ,")


def _hsl(h: float, s: float, light: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, light, s)
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def _hue_of(hex_color: str) -> tuple[float, float]:
    r, g, b = (int(hex_color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4))
    h, _, s = colorsys.rgb_to_hls(r, g, b)
    return h, s


def _palette(rng: random.Random, accent: str | None) -> tuple[tuple[str, ...], str, str]:
    """(1-3 mark colours, light tint, text ink)."""
    n = rng.choices((1, 2, 3), weights=(0.35, 0.45, 0.2))[0]
    if accent is None and rng.random() < 0.15:
        grays = ("#1f1f1f", "#6b6b6b", "#a8a8a8")
        return grays[:n], "#ececec", "#1f1f1f"
    hue, sat = _hue_of(accent) if accent else (rng.random(), rng.uniform(0.45, 0.85))
    primary = accent or _hsl(hue, sat, rng.uniform(0.28, 0.45))
    offset = rng.choice((0.07, -0.07, 0.5, 0.33, -0.33, 0.0))
    second = _hsl(
        hue + offset, min(1.0, sat + 0.1), rng.uniform(0.45, 0.6) if offset == 0.0 else rng.uniform(0.4, 0.55)
    )
    third = rng.choice(("#3a3a3a", _hsl(hue + 0.15, sat, 0.65), "#9a9a9a"))
    ink = rng.choice((primary, primary, "#262626", "#3d3d3d"))
    return (primary, second, third)[:n], _hsl(hue, sat * 0.5, 0.93), ink


def _word(words: list[str], rng: random.Random) -> str | None:
    """One distinctive word of a multi-word name, never the whole name."""
    candidates = [w for w in words if 3 <= len(w) <= MAX_WORD_CHARS and w.isalpha()]
    if len(words) < 2 or not candidates:
        return None
    distinctive = [w for w in candidates if w.lower() not in GENERIC_WORDS]
    word = rng.choice(distinctive or candidates)
    return word.upper() if rng.random() < 0.5 else word


def _brand(rng: random.Random, name: str, accent: str | None) -> _Brand:
    words = [w for w in _strip_legal_form(name).split() if w.lower() not in STOPWORDS] or ["X"]
    letters = "".join(w[0].upper() for w in words if w[0].isalnum())[:3] or "X"
    initials = letters[: rng.choices((1, 2, 3), weights=(0.25, 0.5, 0.25))[0]]
    colors, tint, ink = _palette(rng, accent)
    font, weight = rng.choice(FONTS), rng.choice(("700", "700", "400"))
    return _Brand(letters, initials, _word(words, rng), colors, tint, ink, font, weight)


def _n(x: float) -> str:
    return f"{x:.1f}".removesuffix(".0")


def _el(tag: str, **attrs: object) -> str:
    """A childless SVG element; ``stroke_width`` becomes ``stroke-width``."""
    rendered = "".join(
        f' {k.rstrip("_").replace("_", "-")}="{_n(v) if isinstance(v, float) else v}"' for k, v in attrs.items()
    )
    return f"<{tag}{rendered}/>"


def _text_width(text: str, size: float) -> float:
    return size * sum(UPPER_EM if ch.isupper() else LOWER_EM for ch in text)


def _text(b: _Brand, text: str, x: float, y: float, size: float, fill: str, fit: float | None = None, **attrs) -> str:
    """``text`` centred on (x, y); a word is pinned to its estimated width, capped at ``fit``, and a monogram is
    only ever squeezed, since stretching one or two glyphs to an estimate visibly distorts them."""
    natural = _text_width(text, size)
    width = min(natural, fit) if fit else natural
    pinned = len(text) >= 4 or width < natural
    length = f' textLength="{_n(width)}" lengthAdjust="spacingAndGlyphs"' if pinned else ""
    extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return (
        f'<text x="{_n(x)}" y="{_n(y)}" font-family="{b.font}" font-weight="{b.weight}" font-size="{_n(size)}" '
        f'fill="{fill}" text-anchor="middle" dominant-baseline="central"{length}{extra}>{escape(text)}</text>'
    )


def _c(b: _Brand, i: int) -> str:
    return b.colors[i % len(b.colors)]


# Geometric marks, each drawn in a 100 x 100 box.


def _mark_circles(rng: random.Random, b: _Brand) -> str:
    k = rng.choice((2, 3))
    r = 30 if k == 2 else 26
    centres = [(38, 50), (62, 50)] if k == 2 else [(50, 34), (36, 60), (64, 60)]
    op = rng.choice(("0.85", "0.75", "1"))
    return "".join(_el("circle", cx=x, cy=y, r=r, fill=_c(b, i), opacity=op) for i, (x, y) in enumerate(centres))


def _mark_chevrons(rng: random.Random, b: _Brand) -> str:
    k = rng.choice((2, 3))
    up = rng.random() < 0.5
    cap = rng.choice(("round", "butt"))
    out = []
    for i in range(k):
        y = 30 + i * 22 if up else 70 - i * 22
        tip = y - 22 if up else y + 22
        points = f"14,{y} 50,{tip} 86,{y}"
        out.append(_el("polyline", points=points, fill="none", stroke=_c(b, i), stroke_width=12, stroke_linecap=cap))
    return "".join(out)


def _mark_leaf(rng: random.Random, b: _Brand) -> str:
    angle = rng.choice((-35, -20, 0, 25, 40))
    vein = "#ffffff" if rng.random() < 0.7 else _c(b, 1)
    leaf = _el("path", d="M50 6 C86 26 88 70 50 94 C12 70 14 26 50 6 Z", fill=_c(b, 0))
    leaf += _el("path", d="M50 20 L50 86", stroke=vein, stroke_width=4, fill="none")
    if len(b.colors) > 1 and rng.random() < 0.5:
        leaf += _el("path", d="M50 50 C66 40 72 30 74 22 C62 26 54 36 50 50 Z", fill=_c(b, 1))
    return f'<g transform="rotate({angle} 50 50)">{leaf}</g>'


def _mark_drop(rng: random.Random, b: _Brand) -> str:
    drop = _el("path", d="M50 6 C50 6 82 48 82 64 A32 32 0 0 1 18 64 C18 48 50 6 50 6 Z", fill=_c(b, 0))
    if rng.random() < 0.6:
        shine = "M34 64 A16 16 0 0 0 50 80"
        drop += _el("path", d=shine, stroke="#ffffff", stroke_width=5, fill="none", stroke_linecap="round")
    return drop


def _mark_flame(rng: random.Random, b: _Brand) -> str:
    outer = (
        "M50 4 C60 24 82 36 82 62 C82 82 66 96 50 96 C34 96 18 82 18 62 C18 46 30 38 34 24 C40 34 44 40 48 42 "
        "C50 30 50 16 50 4 Z"
    )
    inner = "M50 46 C56 58 66 64 66 76 C66 86 58 92 50 92 C42 92 34 86 34 76 C34 66 44 60 50 46 Z"
    inner_fill = _c(b, 1) if len(b.colors) > 1 else "#ffffff"
    return _el("path", d=outer, fill=_c(b, 0)) + _el("path", d=inner, fill=inner_fill)


def _mark_gear(rng: random.Random, b: _Brand) -> str:
    teeth = rng.choice((6, 8, 10, 12))
    outer, inner, hole = 46, 36, rng.choice((12, 16, 20))
    pts = []
    for i in range(teeth * 2):
        r = outer if i % 2 == 0 else inner
        for da in (-0.32, 0.32):
            a = math.pi * (i + da) / teeth
            pts.append(f"{_n(50 + r * math.cos(a))} {_n(50 + r * math.sin(a))}")
    circle = f"M{50 + hole} 50 A{hole} {hole} 0 1 0 {50 - hole} 50 A{hole} {hole} 0 1 0 {50 + hole} 50 Z"
    return _el("path", d=f"M{' L'.join(pts)} Z {circle}", fill=_c(b, 0), fill_rule="evenodd")


def _mark_stripes(rng: random.Random, b: _Brand) -> str:
    """A disc cut into horizontal bars."""
    bars, gap = rng.choice((5, 6, 7)), rng.choice((3, 4, 5))
    h = (92 - gap * (bars - 1)) / bars
    out = []
    for i in range(bars):
        y = 4 + i * (h + gap)
        half = math.sqrt(max(0.0, 46**2 - (y + h / 2 - 50) ** 2))
        if rng.random() < 0.15 and 0 < i < bars - 1:
            half *= 0.6
        out.append(_el("rect", x=50 - half, y=y, width=2 * half, height=h, fill=_c(b, i // 3)))
    return "".join(out)


def _mark_blocks(rng: random.Random, b: _Brand) -> str:
    k = rng.choice((2, 3))
    size = 92 / k
    radius = rng.choice((0, 3, 8))
    skip = rng.randrange(k * k) if rng.random() < 0.4 else -1
    odd = rng.randrange(k * k)
    out = []
    for i in range(k * k):
        if i == skip:
            continue
        x, y = 6 + (i % k) * size, 6 + (i // k) * size
        fill = _c(b, 1) if i == odd and len(b.colors) > 1 else _c(b, 0)
        out.append(_el("rect", x=x, y=y, width=size - 4, height=size - 4, rx=radius, fill=fill))
    return "".join(out)


def _mark_roof(rng: random.Random, b: _Brand) -> str:
    out = _el("polyline", points="8,52 50,14 92,52", fill="none", stroke=_c(b, 0), stroke_width=10)
    if rng.random() < 0.5:
        out += _el("rect", x=24, y=52, width=52, height=40, fill=_c(b, 1))
        out += _el("rect", x=44, y=66, width=12, height=26, fill="#ffffff")
    else:
        out += "".join(_el("rect", x=x, y=y, width=10, height=10, fill=_c(b, 1)) for x in (38, 52) for y in (56, 70))
    return out


def _mark_sun(rng: random.Random, b: _Brand) -> str:
    rays = rng.choice((7, 9, 11))
    out = [_el("path", d="M24 66 A26 26 0 0 1 76 66 Z", fill=_c(b, 0))]
    for i in range(rays):
        dx, dy = math.cos(math.pi * (i + 0.5) / rays), math.sin(math.pi * (i + 0.5) / rays)
        out.append(
            _el(
                "line",
                x1=50 - 32 * dx,
                y1=66 - 32 * dy,
                x2=50 - 44 * dx,
                y2=66 - 44 * dy,
                stroke=_c(b, 1),
                stroke_width=5,
                stroke_linecap="round",
            )
        )
    out.append(_el("rect", x=8, y=72, width=84, height=7, fill=_c(b, 2)))
    return "".join(out)


def _mark_waves(rng: random.Random, b: _Brand) -> str:
    k = rng.choice((2, 3))
    amp = rng.choice((8, 10, 12))
    out = []
    for i in range(k):
        y = 50 - (k - 1) * 11 + i * 22
        wave = f"M6 {y} Q 28 {y - amp} 50 {y} T 94 {y}"
        out.append(_el("path", d=wave, fill="none", stroke=_c(b, i), stroke_width=9, stroke_linecap="round"))
    return "".join(out)


def _mark_cube(rng: random.Random, b: _Brand) -> str:
    faces = (b.colors[0], b.tint, "#7a7a7a") if len(b.colors) == 1 else (_c(b, 0), _c(b, 1), _c(b, 2))
    points = ("50,8 88,30 50,52 12,30", "12,30 50,52 50,94 12,72", "88,30 50,52 50,94 88,72")
    return "".join(_el("polygon", points=p, fill=f) for p, f in zip(points, faces, strict=True))


def _mark_peaks(rng: random.Random, b: _Brand) -> str:
    out = _el("polygon", points="4,88 40,22 76,88", fill=_c(b, 0))
    out += _el("polygon", points="40,88 68,40 96,88", fill=_c(b, 1))
    if rng.random() < 0.5:
        out += _el("polygon", points="40,22 50,40 44,36 38,42 31,38", fill="#ffffff")
    return out


def _mark_arc(rng: random.Random, b: _Brand) -> str:
    half_gap = math.radians(rng.choice((25, 35, 45)))
    x0, y0 = 50 + 38 * math.cos(half_gap), 50 + 38 * math.sin(half_gap)
    arc = f"M{_n(x0)} {_n(y0)} A38 38 0 1 1 {_n(x0)} {_n(100 - y0)}"
    return _el("path", d=arc, fill="none", stroke=_c(b, 0), stroke_width=12) + _el(
        "circle", cx=88, cy=50, r=8, fill=_c(b, 1)
    )


MARKS: dict[str, Callable[[random.Random, _Brand], str]] = {
    "circles": _mark_circles,
    "chevrons": _mark_chevrons,
    "leaf": _mark_leaf,
    "drop": _mark_drop,
    "flame": _mark_flame,
    "gear": _mark_gear,
    "stripes": _mark_stripes,
    "blocks": _mark_blocks,
    "roof": _mark_roof,
    "sun": _mark_sun,
    "waves": _mark_waves,
    "cube": _mark_cube,
    "peaks": _mark_peaks,
    "arc": _mark_arc,
}


def _place(mark: str, x: float, y: float, size: float) -> str:
    return f'<g transform="translate({_n(x)} {_n(y)}) scale({size / 100:.3f})">{mark}</g>'


# Styles: each returns (style name, width, height, body) in its own viewBox units.
Style = tuple[str, float, float, str]


def _style_mark(rng: random.Random, b: _Brand) -> Style:
    name = rng.choice(sorted(MARKS))
    return f"mark-{name}", 100, 100, MARKS[name](rng, b)


def _style_monogram_circle(rng: random.Random, b: _Brand) -> Style:
    text = b.initials[:2]
    if rng.random() < 0.6:
        bg, fg = _el("circle", cx=50, cy=50, r=48, fill=_c(b, 0)), "#ffffff"
    else:
        bg, fg = _el("circle", cx=50, cy=50, r=44, fill="none", stroke=_c(b, 0), stroke_width=6), b.ink
    return "monogram-circle", 100, 100, bg + _text(b, text, 50, 52, 52 if len(text) == 1 else 40, fg, fit=66)


def _style_monogram_square(rng: random.Random, b: _Brand) -> Style:
    radius = rng.choice((0, 6, 16))
    bg = _el("rect", x=2, y=2, width=96, height=96, rx=radius, fill=_c(b, 0))
    if radius == 0 and len(b.colors) > 1 and rng.random() < 0.4:
        bg += _el("rect", x=2, y=78, width=96, height=20, fill=_c(b, 1))
    size = {1: 60, 2: 46, 3: 36}[len(b.initials)]
    return "monogram-square", 100, 100, bg + _text(b, b.initials, 50, 48, size, "#ffffff", fit=80)


def _style_monogram_shield(rng: random.Random, b: _Brand) -> Style:
    body = _el("path", d="M50 4 L92 16 L92 52 C92 76 72 92 50 100 C28 92 8 76 8 52 L8 16 Z", fill=_c(b, 0))
    if rng.random() < 0.5:
        inner = "M50 12 L84 22 L84 52 C84 72 68 85 50 92 C32 85 16 72 16 52 L16 22 Z"
        body += _el("path", d=inner, fill="none", stroke="#ffffff", stroke_width=3)
    return "monogram-shield", 100, 104, body + _text(b, b.initials[:1], 50, 52, 50, "#ffffff")


def _style_monogram_diamond(rng: random.Random, b: _Brand) -> Style:
    body = _el("polygon", points="50,2 98,50 50,98 2,50", fill=_c(b, 0))
    if len(b.colors) > 1:
        body += _el("polygon", points="50,2 98,50 74,50 50,26 26,50 2,50", fill=_c(b, 1), opacity="0.9")
    return "monogram-diamond", 100, 100, body + _text(b, b.initials[:2], 50, 54, 36, "#ffffff", fit=54)


def _style_badge_ring(rng: random.Random, b: _Brand) -> Style:
    body = _el("circle", cx=50, cy=50, r=47, fill="none", stroke=_c(b, 0), stroke_width=3)
    body += _el("circle", cx=50, cy=50, r=40, fill="none", stroke=_c(b, 0), stroke_width=rng.choice((1, 1.5, 6)))
    if rng.random() < 0.6:
        body += _el("circle", cx=16, cy=50, r=2.5, fill=_c(b, 1)) + _el("circle", cx=84, cy=50, r=2.5, fill=_c(b, 1))
    body += _el("line", x1=32, y1=68, x2=68, y2=68, stroke=_c(b, 1), stroke_width=2)
    return "badge-ring", 100, 100, body + _text(b, b.initials, 50, 48, 32, b.ink, fit=52)


def _style_initials_bar(rng: random.Random, b: _Brand) -> Style:
    text = b.initials if len(b.initials) > 1 else b.letters
    w = 60 + 42 * len(text)
    bar = w - 16
    body = _text(b, text, w / 2, 44, 60, b.ink, fit=bar, letter_spacing="2")
    if rng.random() < 0.5:
        body += _el("rect", x=8, y=82, width=bar, height=8, fill=_c(b, 1))
    else:
        body += _el("rect", x=8, y=82, width=bar * 0.4, height=8, fill=_c(b, 0))
        body += _el("rect", x=8 + bar * 0.45, y=82, width=bar * 0.55, height=8, fill=_c(b, 1))
    return "initials-bar", w, 100, body


def _style_framed_initials(rng: random.Random, b: _Brand) -> Style:
    text = b.initials if len(b.initials) > 1 else b.letters
    w = 60 + 40 * len(text)
    body = _el("rect", x=4, y=4, width=w - 8, height=92, fill="none", stroke=_c(b, 0), stroke_width=5)
    cx = w / 2
    if rng.random() < 0.5:
        body += _el("rect", x=4, y=4, width=18, height=92, fill=_c(b, 0))
        cx = 22 + (w - 26) / 2
    return "framed-initials", w, 100, body + _text(b, text, cx, 52, 50, b.ink, fit=w - 50, letter_spacing="3")


def _style_mark_wordmark(rng: random.Random, b: _Brand) -> Style:
    mark = MARKS[rng.choice(sorted(MARKS))](rng, b)
    text = b.word or b.initials
    text_w = _text_width(text, 44)
    body = _place(mark, 4, 6, 88) + _text(b, text, 110 + text_w / 2, 50, 44, b.ink, fit=text_w)
    if rng.random() < 0.4:
        body += _el("rect", x=110, y=80, width=text_w, height=4, fill=_c(b, 1))
    return "mark-wordmark", 120 + text_w, 100, body


def _style_mark_stacked(rng: random.Random, b: _Brand) -> Style:
    mark = MARKS[rng.choice(sorted(MARKS))](rng, b)
    text = b.word or b.initials
    text_w = _text_width(text, 34)
    w = max(100.0, text_w + 16)
    return "mark-stacked", w, 118, _place(mark, w / 2 - 36, 2, 72) + _text(b, text, w / 2, 96, 34, b.ink, fit=text_w)


def _style_wordmark_flourish(rng: random.Random, b: _Brand) -> Style:
    text = b.word or b.initials
    text_w = _text_width(text, 56)
    w = text_w + 40
    body = _text(b, text, 20 + text_w / 2, 46, 56, b.ink, fit=text_w)
    flourish = rng.choice(("dot", "swash", "bar"))
    if flourish == "dot":
        body += _el("circle", cx=w - 10, cy=64, r=8, fill=_c(b, 1))
    elif flourish == "swash":
        swash = f"M20 86 Q {_n(w / 2)} 74 {_n(w - 20)} 86"
        body += _el("path", d=swash, stroke=_c(b, 1), stroke_width=6, fill="none", stroke_linecap="round")
    else:
        body += _el("rect", x=20, y=4, width=text_w * 0.3, height=7, fill=_c(b, 0))
    return "wordmark-flourish", w, 100, body


STYLES: dict[Callable[[random.Random, _Brand], Style], float] = {
    _style_mark: 3.0,
    _style_monogram_circle: 1.2,
    _style_monogram_square: 1.0,
    _style_monogram_shield: 0.6,
    _style_monogram_diamond: 0.5,
    _style_badge_ring: 0.8,
    _style_initials_bar: 0.8,
    _style_framed_initials: 0.6,
    _style_mark_wordmark: 2.0,
    _style_mark_stacked: 0.8,
    _style_wordmark_flourish: 0.8,
}


def build_logo(rng: random.Random, name: str, accent: str | None = None) -> str:
    """An inline SVG logo for the company ``name`` (legal forms ignored), deterministic in ``rng``. ``accent`` (a
    ``#rrggbb`` colour) pins the main colour. The root carries ``class="logo logo-<style>"`` and a pixel size."""
    brand = _brand(rng, name, accent)
    style = rng.choices(list(STYLES), weights=list(STYLES.values()))[0]
    kind, w, h, body = style(rng, brand)
    height = rng.choice((36, 44, 52, 60, 72)) if w / h > 1.6 else rng.choice((44, 52, 60, 72, 84))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="logo logo-{kind}" viewBox="0 0 {_n(w)} {_n(h)}" '
        f'width="{_n(height * w / h)}" height="{height}">{body}</svg>'
    )
