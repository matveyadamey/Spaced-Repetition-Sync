"""Detect LaTeX in card text and render the whole card as one PNG.

Uses matplotlib.mathtext for formulas (no system TeX) and Pillow for layout so
formulas appear inline in the text. Supports Obsidian-style
$...$, $$...$$, \\(...\\), \\[...\\].
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib import mathtext  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

logger = logging.getLogger(__name__)

_LATEX_DISPLAY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\$\$(.+?)\$\$", re.DOTALL),
    re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
)
_LATEX_INLINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\\\((.+?)\\\)", re.DOTALL),
    re.compile(r"(?<!\$)\$(?!\$)(.+?)(?<!\$)\$(?!\$)", re.DOTALL),
)
_LATEX_PATTERNS: tuple[tuple[re.Pattern[str], bool], ...] = tuple(
    (p, True) for p in _LATEX_DISPLAY_PATTERNS
) + tuple((p, False) for p in _LATEX_INLINE_PATTERNS)

_CANVAS_WIDTH = 900
_PADDING = 28
_LINE_GAP = 10
_TEXT_SIZE = 32
_BG = (255, 255, 255)
_FG = (20, 20, 20)
_MATH_DPI = 200
_MATH_SCALE = 0.85

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    str(Path(__file__).resolve().parents[2] / "fonts" / "DejaVuSans.ttf"),
)


@dataclass(frozen=True)
class Segment:
    kind: str  # "text" | "math"
    content: str
    display: bool = False


@dataclass(frozen=True)
class _Atom:
    """Layout atom: word, explicit break, or math image."""

    kind: str  # "word" | "break" | "math"
    text: str = ""
    image: Image.Image | None = None
    display: bool = False


def contains_latex(text: str) -> bool:
    if not text:
        return False
    return any(p.search(text) for p, _ in _LATEX_PATTERNS)


def extract_latex_bodies(text: str) -> list[str]:
    """Return formula bodies in appearance order (without delimiters)."""
    return [seg.content for seg in tokenize(text) if seg.kind == "math"]


def tokenize(text: str) -> list[Segment]:
    """Split card text into plain-text and math segments."""
    if not text:
        return []

    spans: list[tuple[int, int, str, bool]] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= a or start >= b) for a, b in occupied)

    for pattern, display in _LATEX_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if _overlaps(start, end):
                continue
            body = match.group(1).strip()
            if not body:
                continue
            spans.append((start, end, body, display))
            occupied.append((start, end))

    spans.sort(key=lambda item: item[0])
    segments: list[Segment] = []
    cursor = 0
    for start, end, body, display in spans:
        if start > cursor:
            segments.append(Segment("text", text[cursor:start]))
        segments.append(Segment("math", body, display=display))
        cursor = end
    if cursor < len(text):
        segments.append(Segment("text", text[cursor:]))
    return segments


def render_latex_png(latex_body: str, *, dpi: int = _MATH_DPI) -> bytes | None:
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


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _math_image(body: str, *, max_width: int) -> Image.Image | None:
    png = render_latex_png(body)
    if png is None:
        return None
    img = Image.open(BytesIO(png)).convert("RGBA")
    if _MATH_SCALE != 1.0:
        img = img.resize(
            (max(1, int(img.width * _MATH_SCALE)), max(1, int(img.height * _MATH_SCALE))),
            Image.Resampling.LANCZOS,
        )
    if img.width > max_width:
        scale = max_width / img.width
        img = img.resize(
            (max_width, max(1, int(img.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return img


def _measure_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont
) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text or "Ag", font=font)
    return box[2] - box[0], box[3] - box[1]


def _segments_to_atoms(
    segments: list[Segment],
    *,
    max_width: int,
) -> list[_Atom]:
    atoms: list[_Atom] = []
    for seg in segments:
        if seg.kind == "text":
            parts = seg.content.split("\n")
            for i, part in enumerate(parts):
                if i > 0:
                    atoms.append(_Atom("break"))
                words = part.split(" ")
                for j, word in enumerate(words):
                    if not word and j == len(words) - 1:
                        continue
                    # Keep spaces between words as part of the next word token
                    token = word if j == 0 else f" {word}"
                    if token == "" or token == " ":
                        continue
                    atoms.append(_Atom("word", text=token))
            continue

        img = _math_image(seg.content, max_width=max_width)
        if img is None:
            fallback = f" ${seg.content}$ "
            atoms.append(_Atom("word", text=fallback))
            continue
        if seg.display:
            atoms.append(_Atom("break"))
            atoms.append(_Atom("math", image=img, display=True))
            atoms.append(_Atom("break"))
        else:
            atoms.append(_Atom("math", image=img, display=False))
    return atoms


def _pack_lines(
    atoms: list[_Atom],
    draw: ImageDraw.ImageDraw,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[list[_Atom]]:
    lines: list[list[_Atom]] = [[]]
    x = 0

    def line_break() -> None:
        nonlocal x
        if lines[-1]:
            lines.append([])
        x = 0

    for atom in atoms:
        if atom.kind == "break":
            line_break()
            continue

        if atom.kind == "math":
            assert atom.image is not None
            width = atom.image.width
            if atom.display:
                if lines[-1]:
                    line_break()
                lines[-1].append(atom)
                line_break()
                continue
            if x > 0 and x + width > max_width:
                line_break()
            lines[-1].append(atom)
            x += width + 4
            continue

        # word
        w, _ = _measure_text(draw, atom.text, font)
        if x > 0 and x + w > max_width:
            line_break()
            # Drop leading space on wrapped line
            text = atom.text.lstrip(" ")
            if not text:
                continue
            atom = _Atom("word", text=text)
            w, _ = _measure_text(draw, atom.text, font)
        # Hard-split oversized token
        if w > max_width and atom.text:
            remaining = atom.text.lstrip(" ")
            while remaining:
                lo, hi, cut = 1, len(remaining), 1
                while lo <= hi:
                    mid = (lo + hi) // 2
                    tw, _ = _measure_text(draw, remaining[:mid], font)
                    if tw <= max_width:
                        cut = mid
                        lo = mid + 1
                    else:
                        hi = mid - 1
                chunk = remaining[:cut]
                lines[-1].append(_Atom("word", text=chunk))
                remaining = remaining[cut:]
                if remaining:
                    line_break()
            x = _measure_text(draw, lines[-1][-1].text, font)[0] if lines[-1] else 0
            continue

        lines[-1].append(atom)
        x += w

    while lines and not lines[-1]:
        lines.pop()
    return lines or [[]]


def render_card_png(text: str) -> bytes | None:
    """Render full card text with inline/display formulas into one PNG."""
    if not contains_latex(text):
        return None

    font = _load_font(_TEXT_SIZE)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    content_width = _CANVAS_WIDTH - 2 * _PADDING
    base_line_h = max(_measure_text(probe, "Ag", font)[1] + 8, int(_TEXT_SIZE * 1.3))

    atoms = _segments_to_atoms(tokenize(text), max_width=content_width)
    lines = _pack_lines(atoms, probe, font, content_width)

    line_heights: list[int] = []
    for line in lines:
        h = base_line_h
        for atom in line:
            if atom.kind == "math" and atom.image is not None:
                h = max(h, atom.image.height + 6)
        line_heights.append(h)

    total_h = _PADDING * 2 + sum(line_heights) + _LINE_GAP * max(0, len(lines) - 1)
    canvas = Image.new("RGB", (_CANVAS_WIDTH, max(total_h, _PADDING * 2 + base_line_h)), _BG)
    draw = ImageDraw.Draw(canvas)

    y = _PADDING
    for line, h in zip(lines, line_heights, strict=True):
        only_display = len(line) == 1 and line[0].kind == "math" and line[0].display
        if only_display and line[0].image is not None:
            img = line[0].image
            x = (_CANVAS_WIDTH - img.width) // 2
            canvas.paste(img, (x, y + (h - img.height) // 2), img)
        else:
            x = _PADDING
            for atom in line:
                if atom.kind == "word":
                    tw, th = _measure_text(draw, atom.text, font)
                    draw.text((x, y + (h - th) // 2), atom.text, font=font, fill=_FG)
                    x += tw
                elif atom.kind == "math" and atom.image is not None:
                    img = atom.image
                    canvas.paste(img, (x, y + (h - img.height) // 2), img)
                    x += img.width + 4
        y += h + _LINE_GAP

    out = BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def render_text_formulas(text: str) -> tuple[str | None, bytes | None]:
    """
    Prepare Telegram payload for text that may contain LaTeX.

    Returns (caption_or_none, png_bytes_or_none).
    - No LaTeX: (original text, None) — send as normal text message.
    - With LaTeX: (None, full-card PNG) — send as photo; all text is in the image.
    """
    if not contains_latex(text):
        return text, None

    png = render_card_png(text)
    if png is None:
        return text, None
    return None, png
