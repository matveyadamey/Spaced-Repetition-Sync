"""Detect LaTeX in card text and render formulas to PNG.

Uses matplotlib.mathtext (same rendering approach as latex2image / common
tutorials) so Docker/Railway does not need a system TeX or poppler install.
Supports Obsidian-style $...$, $$...$$, \\(...\\), \\[...\\].
"""

from __future__ import annotations

import logging
import re
from io import BytesIO

import matplotlib

matplotlib.use("Agg")

from matplotlib import mathtext  # noqa: E402
from PIL import Image  # noqa: E402

logger = logging.getLogger(__name__)

# Order matters: $$ before $, \[ before \(
_LATEX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\$\$(.+?)\$\$", re.DOTALL),
    re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
    re.compile(r"\\\((.+?)\\\)", re.DOTALL),
    re.compile(r"(?<!\$)\$(?!\$)(.+?)(?<!\$)\$(?!\$)", re.DOTALL),
)

_FORMULA_PLACEHOLDER = "▢"


def contains_latex(text: str) -> bool:
    if not text:
        return False
    return any(p.search(text) for p in _LATEX_PATTERNS)


def extract_latex_bodies(text: str) -> list[str]:
    """Return formula bodies in appearance order (without delimiters)."""
    if not text:
        return []

    spans: list[tuple[int, int, str]] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= a or start >= b) for a, b in occupied)

    for pattern in _LATEX_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if _overlaps(start, end):
                continue
            body = match.group(1).strip()
            if not body:
                continue
            spans.append((start, end, body))
            occupied.append((start, end))

    spans.sort(key=lambda item: item[0])
    return [body for _, _, body in spans]


def strip_latex_to_caption(text: str, *, placeholder: str = _FORMULA_PLACEHOLDER) -> str:
    """Replace LaTeX snippets with a placeholder for Telegram caption."""
    if not text:
        return ""
    result = text
    for pattern in _LATEX_PATTERNS:
        result = pattern.sub(placeholder, result)
    result = re.sub(r"[ \t]+\n", "\n", result)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def render_latex_png(latex_body: str, *, dpi: int = 200) -> bytes | None:
    """Render one math expression to PNG bytes. Returns None on failure."""
    expr = latex_body.strip()
    if not expr:
        return None
    if not (expr.startswith("$") or expr.startswith(r"\(")):
        expr = f"${expr}$"

    buf = BytesIO()
    try:
        mathtext.math_to_image(expr, buf, dpi=dpi, format="png", color="black")
    except Exception:
        logger.exception("Failed to render LaTeX: %s", latex_body[:120])
        return None
    return buf.getvalue()


def stack_pngs(pngs: list[bytes], *, padding: int = 16, bg: str = "white") -> bytes:
    """Stack PNG images vertically into one PNG."""
    if not pngs:
        raise ValueError("pngs must not be empty")
    if len(pngs) == 1:
        return pngs[0]

    images = [Image.open(BytesIO(data)).convert("RGBA") for data in pngs]
    width = max(img.width for img in images) + padding * 2
    height = sum(img.height for img in images) + padding * (len(images) + 1)
    canvas = Image.new("RGB", (width, height), bg)
    y = padding
    for img in images:
        x = (width - img.width) // 2
        canvas.paste(img, (x, y), img)
        y += img.height + padding

    out = BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def render_text_formulas(text: str) -> tuple[str, bytes | None]:
    """
    Prepare Telegram payload for text that may contain LaTeX.

    Returns (caption, png_bytes_or_none).
    If no formulas or all renders fail, png_bytes is None and caption is original text.
    """
    bodies = extract_latex_bodies(text)
    if not bodies:
        return text, None

    rendered: list[bytes] = []
    for body in bodies:
        png = render_latex_png(body)
        if png is not None:
            rendered.append(png)

    if not rendered:
        return text, None

    caption = strip_latex_to_caption(text)
    if not caption or set(caption) <= set(_FORMULA_PLACEHOLDER + " \n"):
        caption = "Формула"

    # Telegram caption limit is 1024
    if len(caption) > 1024:
        caption = caption[:1021] + "..."

    return caption, stack_pngs(rendered)
