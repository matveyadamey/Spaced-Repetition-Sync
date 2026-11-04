from aiogram.types import (
    InputRichBlockMathematicalExpression,
    InputRichBlockParagraph,
    RichTextMathematicalExpression,
)
from app.services.latex_service import (
    build_rich_message,
    contains_latex,
    extract_latex_bodies,
    tokenize,
)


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
    assert build_rich_message("Просто текст") is None


def test_inline_formula_stays_in_paragraph():
    rich = build_rich_message(r"Сумма $a+b$ равна c")
    assert rich.blocks == [
        InputRichBlockParagraph(
            text=["Сумма ", RichTextMathematicalExpression(expression="a+b"), " равна c"]
        )
    ]


def test_display_formula_and_newlines_become_blocks():
    rich = build_rich_message("Найдите\n$$\\int_0^1 x\\,dx$$\nи сравните\n\nс $1/2$.")
    assert rich.blocks == [
        InputRichBlockParagraph(text=["Найдите"]),
        InputRichBlockMathematicalExpression(expression=r"\int_0^1 x\,dx"),
        InputRichBlockParagraph(text=["и сравните"]),
        InputRichBlockParagraph(text=["с ", RichTextMathematicalExpression(expression="1/2"), "."]),
    ]


def test_only_formula():
    rich = build_rich_message(r"$$\int_0^1 x dx$$")
    assert rich.blocks == [InputRichBlockMathematicalExpression(expression=r"\int_0^1 x dx")]


def test_special_characters_are_not_escaped():
    rich = build_rich_message(r"a < b & c: $\begin{matrix} 1 & 2 \end{matrix}$")
    assert rich.blocks[0].text[0] == "a < b & c: "
    assert rich.blocks[0].text[1].expression == r"\begin{matrix} 1 & 2 \end{matrix}"
