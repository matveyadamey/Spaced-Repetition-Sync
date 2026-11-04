"""Detect LaTeX in card text and convert it to a native Telegram rich message.

Formulas are sent as Bot API rich message blocks, which Telegram clients render
themselves. Supports Obsidian-style $...$, $$...$$, \\(...\\), \\[...\\].
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from aiogram.types import (
    InputRichBlockMathematicalExpression,
    InputRichBlockParagraph,
    InputRichMessage,
    RichTextMathematicalExpression,
)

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


@dataclass(frozen=True)
class Segment:
    kind: str  # "text" | "math"
    content: str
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


def build_rich_message(text: str, *, force: bool = False) -> InputRichMessage | None:
    """Convert card text to a rich message; None if there is no LaTeX and force is off."""
    if not force and not contains_latex(text):
        return None

    blocks: list[InputRichBlockParagraph | InputRichBlockMathematicalExpression] = []
    line: list[str | RichTextMathematicalExpression] = []

    def flush_line() -> None:
        if line and isinstance(line[0], str):
            line[0] = line[0].lstrip()
        if line and isinstance(line[-1], str):
            line[-1] = line[-1].rstrip()
        parts = [part for part in line if part != ""]
        if parts:
            blocks.append(InputRichBlockParagraph(text=parts))
        line.clear()

    for seg in tokenize(text):
        if seg.kind == "text":
            for i, part in enumerate(seg.content.split("\n")):
                if i > 0:
                    flush_line()
                if part:
                    line.append(part)
        elif seg.display:
            flush_line()
            blocks.append(InputRichBlockMathematicalExpression(expression=seg.content))
        else:
            line.append(RichTextMathematicalExpression(expression=seg.content))
    flush_line()

    return InputRichMessage(blocks=blocks)
