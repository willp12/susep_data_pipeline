from __future__ import annotations

import pytest

from src.deck.fmt import NBSP
from src.deck.metrics import Run, line_widths, parse, text_height, text_width


def test_width_grows_with_size_and_weight() -> None:
    assert text_width("Prêmio", 24) == pytest.approx(2 * text_width("Prêmio", 12))
    assert text_width("Prêmio", 12, bold=True) > text_width("Prêmio", 12)


def test_arial_digits_have_the_published_width() -> None:
    # 1139/2048 of an em: the widths come from the font itself.
    assert text_width("0", 72) == pytest.approx(1139 / 2048, abs=1e-4)


def test_lines_break_between_words() -> None:
    word = text_width("palavra", 14)
    lines = line_widths([Run("palavra palavra palavra")], 2.5 * word, 14)
    assert len(lines) == 2
    assert lines[0] == pytest.approx(2 * word + text_width(" ", 14))
    assert lines[1] == pytest.approx(word)


def test_a_non_breaking_space_holds_the_line_together() -> None:
    width = 1.5 * text_width("R$ 369", 14)
    assert len(line_widths([Run("alta de R$ 369")], width, 14)) == 2
    together = line_widths([Run(f"alta de R${NBSP}369")], width, 14)
    assert together[-1] == pytest.approx(text_width(f"R${NBSP}369", 14))


def test_a_word_wider_than_the_box_is_chopped() -> None:
    assert len(line_widths([Run("x" * 100)], 1.0, 14)) > 5


def test_parse_reads_bold() -> None:
    assert parse("sobe **8,3** pontos") == [
        Run("sobe "),
        Run("8,3", bold=True),
        Run(" pontos"),
    ]
    assert parse("") == [Run("")]


def test_a_line_that_fills_the_box_counts_as_broken() -> None:
    # PowerPoint and LibreOffice disagree on the last hundredth of an inch.
    width = text_width("palavra palavra", 14)
    assert len(line_widths([Run("palavra palavra")], width, 14)) == 2
    assert len(line_widths([Run("palavra palavra")], width + 0.02, 14)) == 1


def test_a_line_takes_what_both_programs_give_it() -> None:
    assert text_height([[Run("a")]], 5, 10) == pytest.approx(12 / 72)


def test_height_counts_lines_and_gaps() -> None:
    one = text_height([[Run("a")]], 5, 14)
    assert text_height([[Run("a")], [Run("b")]], 5, 14, gap=6) == pytest.approx(2 * one + 6 / 72)
