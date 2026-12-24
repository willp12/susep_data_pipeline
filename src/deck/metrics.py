"""Measures text before it is rendered.

PowerPoint never tells us that a title took three lines or that a paragraph
ran past its box, so the engine works it out from the width of each character
(``font_widths.json``). It can then report the problem while there is still
someone to fix the text, instead of publishing a broken slide.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.deck.fmt import keep_together
from src.deck.theme import Color

_WIDTHS_FILE = Path(__file__).with_name("font_widths.json")
_UNKNOWN_CHAR = 0.6  # em; a bit wider than the average letter
_LEADING = {"georgia": 1.14, "arial": 1.17}
# Renderers round glyph positions, so allow a hair more than the box.
_SLACK = 0.04
_BOLD = re.compile(r"\*\*(.+?)\*\*")


@dataclass(frozen=True)
class Run:
    """A stretch of text with one style. ``None`` = inherit from the box."""

    text: str
    bold: bool | None = None
    size: float | None = None
    color: Color | None = None


Paragraph = Sequence[Run]


def parse(text: str) -> list[Run]:
    """Turn ``**bold**`` markup into runs, keeping figures and units together."""
    parts = _BOLD.split(keep_together(text))
    return [
        Run(part, bold=True if index % 2 else None) for index, part in enumerate(parts) if part
    ] or [Run("")]


@lru_cache(maxsize=1)
def _widths() -> dict[str, dict[str, float]]:
    data: dict[str, dict[str, float]] = json.loads(_WIDTHS_FILE.read_text(encoding="utf-8"))
    return data


def text_width(text: str, size: float, *, bold: bool = False, serif: bool = False) -> float:
    """Width in inches of ``text`` on a single line."""
    face = "georgia" if serif else "arial-bold" if bold else "arial"
    table = _widths()[face]
    return sum(table.get(char, _UNKNOWN_CHAR) for char in text) * size / 72


def line_widths(
    paragraph: Paragraph, width: float, size: float, *, bold: bool = False, serif: bool = False
) -> list[float]:
    """Break a paragraph into lines the way PowerPoint does; return their widths."""
    glyphs = [
        (
            char,
            text_width(
                char, run.size or size, bold=bold if run.bold is None else run.bold, serif=serif
            ),
        )
        for run in paragraph
        for char in run.text
    ]
    width = max(width, 0.05)  # a box squeezed to nothing still ends
    limit = width + _SLACK
    lines: list[float] = []
    line = word = space = 0.0
    for char, advance in [*glyphs, (" ", 0.0)]:
        if char != " ":
            word += advance
            continue
        if line and line + space + word > limit:
            lines.append(line)
            line = space = 0.0
        line += space + word
        while line > limit:  # one word wider than the box gets chopped
            lines.append(width)
            line -= width
        word, space = 0.0, advance
    return [*lines, line]


def text_height(
    paragraphs: Sequence[Paragraph],
    width: float,
    size: float,
    *,
    bold: bool = False,
    gap: float = 0.0,
    serif: bool = False,
) -> float:
    """Height in inches of the paragraphs in a box ``width`` wide, ``gap`` points apart."""
    leading = _LEADING["georgia" if serif else "arial"]
    total = 0.0
    for paragraph in paragraphs:
        tallest = max((run.size or size for run in paragraph), default=size)
        lines = len(line_widths(paragraph, width, size, bold=bold, serif=serif))
        total += lines * tallest * leading / 72
    return total + gap / 72 * max(len(paragraphs) - 1, 0)


def widest_word(text: str, size: float, *, bold: bool = False) -> float:
    """Width of the longest unbreakable word, in inches."""
    return max((text_width(word, size, bold=bold) for word in text.split(" ")), default=0.0)
