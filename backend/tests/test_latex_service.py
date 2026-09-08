from io import BytesIO

from app.services.latex_service import (
    contains_latex,
    extract_latex_bodies,
    render_latex_png,
    render_text_formulas,
    stack_pngs,
    strip_latex_to_caption,
)
from PIL import Image


def test_contains_and_extract_dollar_and_brackets():
    text = r"Интеграл $\int_0^1 x\,dx$ и блок $$\frac{a}{b}$$ плюс \(x^2\) и \[y=1\]"
    assert contains_latex(text)
    bodies = extract_latex_bodies(text)
    assert bodies == [r"\int_0^1 x\,dx", r"\frac{a}{b}", "x^2", "y=1"]


def test_no_latex():
    assert not contains_latex("Просто текст без формул?")
    assert extract_latex_bodies("Просто текст") == []
    caption, png = render_text_formulas("Просто текст")
    assert caption == "Просто текст"
    assert png is None


def test_strip_latex_to_caption():
    caption = strip_latex_to_caption(r"Найдите $\sqrt{2}$ и ответ")
    assert "Найдите" in caption
    assert "ответ" in caption
    assert "$" not in caption


def test_render_latex_png_produces_image():
    png = render_latex_png(r"\frac{1}{2}")
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(BytesIO(png))
    assert img.width > 0 and img.height > 0


def test_render_text_formulas_returns_stacked_image():
    caption, png = render_text_formulas(r"Сумма $a+b$ и частное $\frac{1}{2}$")
    assert png is not None
    assert "Сумма" in caption
    assert "$" not in caption
    img = Image.open(BytesIO(png))
    assert img.height > 10


def test_stack_single_png_passthrough():
    one = render_latex_png("x")
    assert one is not None
    assert stack_pngs([one]) == one


def test_only_formula_caption_fallback():
    caption, png = render_text_formulas(r"$$\int_0^1 x dx$$")
    assert png is not None
    assert caption == "Формула"
