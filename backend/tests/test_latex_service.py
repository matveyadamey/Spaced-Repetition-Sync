from io import BytesIO

from app.services.latex_service import (
    contains_latex,
    extract_latex_bodies,
    render_card_png,
    render_latex_png,
    render_text_formulas,
    tokenize,
)
from PIL import Image


def test_contains_and_extract_dollar_and_brackets():
    text = r"Интеграл $\int_0^1 x\,dx$ и блок $$\frac{a}{b}$$ плюс \(x^2\) и \[y=1\]"
    assert contains_latex(text)
    bodies = extract_latex_bodies(text)
    assert bodies == [r"\int_0^1 x\,dx", r"\frac{a}{b}", "x^2", "y=1"]


def test_tokenize_marks_display_vs_inline():
    segs = tokenize(r"До $a$ и $$\frac{1}{2}$$ после")
    kinds = [(s.kind, s.display) for s in segs]
    assert ("math", False) in kinds
    assert ("math", True) in kinds


def test_no_latex():
    assert not contains_latex("Просто текст без формул?")
    assert extract_latex_bodies("Просто текст") == []
    caption, png = render_text_formulas("Просто текст")
    assert caption == "Просто текст"
    assert png is None


def test_render_latex_png_produces_image():
    png = render_latex_png(r"\frac{1}{2}")
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(BytesIO(png))
    assert img.width > 0 and img.height > 0


def test_render_text_formulas_returns_full_card_image():
    caption, png = render_text_formulas(r"Сумма $a+b$ и частное $\frac{1}{2}$")
    assert caption is None
    assert png is not None
    img = Image.open(BytesIO(png))
    assert img.width >= 800
    assert img.height > 40


def test_render_card_png_handles_multiline_and_display():
    text = "Найдите интеграл\n$$\\int_0^1 x\\,dx$$\nи сравните с $1/2$."
    png = render_card_png(text)
    assert png is not None
    img = Image.open(BytesIO(png))
    assert img.height > 80


def test_only_formula_still_renders():
    caption, png = render_text_formulas(r"$$\int_0^1 x dx$$")
    assert caption is None
    assert png is not None
