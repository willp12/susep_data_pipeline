"""Drawing surface: one slide, measured in inches, that reports what doesn't fit."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from lxml import etree
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.slide import Slide
from pptx.util import Pt

from src.deck import theme
from src.deck.metrics import Paragraph, parse, text_height
from src.deck.template import emu
from src.deck.theme import SLOT, Box, Color

Align = Literal["left", "center", "right"]
Anchor = Literal["top", "middle", "bottom"]
Content = str | Sequence[str | Paragraph]

ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}
_ANCHOR = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}


def as_paragraphs(content: Content) -> list[Paragraph]:
    items = [content] if isinstance(content, str) else content
    return [parse(item) if isinstance(item, str) else item for item in items]


def fill_with(target: Any, fill: Color | str) -> None:
    """Fill a shape or cell with a theme colour, or with a hex for computed tints."""
    target.fill.solid()
    if isinstance(fill, Color):
        target.fill.fore_color.theme_color = SLOT[fill]
    else:
        target.fill.fore_color.rgb = RGBColor.from_string(fill)


def write_runs(
    target: Any, paragraph: Paragraph, *, size: float, color: Color, bold: bool = False
) -> None:
    """Add the runs to a python-pptx paragraph, marked as Portuguese for the spell checker."""
    for item in paragraph:
        run = target.add_run()
        run.text = item.text
        run.font.size = Pt(item.size or size)
        run.font.bold = bold if item.bold is None else item.bold
        run.font.color.theme_color = SLOT[item.color or color]
        run._r.get_or_add_rPr().set("lang", "pt-BR")


class Canvas:
    def __init__(self, slide: Slide, number: int, problems: list[str]) -> None:
        self.slide = slide
        self._number = number
        self._problems = problems

    def problem(self, message: str) -> None:
        """Record something the author of the slide should fix."""
        self._problems.append(f"slide {self._number}: {message}")

    def text(
        self,
        box: Box,
        content: Content,
        *,
        name: str,
        size: float = theme.BODY_SIZE,
        color: Color = Color.INK,
        bold: bool = False,
        align: Align = "left",
        anchor: Anchor = "top",
        gap: float = 0.0,
    ) -> None:
        """Write paragraphs into a box, ``gap`` points apart."""
        paragraphs = as_paragraphs(content)
        shape = self.slide.shapes.add_textbox(emu(box.x), emu(box.y), emu(box.w), emu(box.h))
        shape.name = name
        frame = shape.text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = _ANCHOR[anchor]
        for index, paragraph in enumerate(paragraphs):
            target = frame.add_paragraph() if index else frame.paragraphs[0]
            target.alignment = ALIGN[align]
            if index and gap:
                target.space_before = Pt(gap)
            write_runs(target, paragraph, size=size, color=color, bold=bold)
        self.check_height(name, paragraphs, box.w, box.h, size=size, bold=bold, gap=gap)

    def check_height(
        self,
        name: str,
        paragraphs: Sequence[Paragraph],
        width: float,
        height: float,
        *,
        size: float,
        bold: bool = False,
        gap: float = 0.0,
    ) -> None:
        needed = text_height(paragraphs, width, size, bold=bold, gap=gap)
        if needed > height + 0.03:
            sample = "".join(run.text for run in paragraphs[0])[:50]
            self.problem(
                f'{name} is too long, cut about {100 * (1 - height / needed):.0f}%: "{sample}..."'
            )

    def rect(self, box: Box, fill: Color | str, *, name: str) -> None:
        shape = self.slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, emu(box.x), emu(box.y), emu(box.w), emu(box.h)
        )
        shape.name = name
        _drop_style(shape)
        fill_with(shape, fill)
        shape.line.fill.background()

    def rule(self, x: float, y: float, w: float, *, name: str = "Divisória") -> None:
        """A thin horizontal line."""
        line = self.slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, emu(x), emu(y), emu(x + w), emu(y)
        )
        line.name = name
        _drop_style(line)
        line.line.color.theme_color = SLOT[Color.CONTEXT]
        line.line.width = Pt(0.75)


def _drop_style(shape: Any) -> None:
    """Remove the default shape style, which would bring its own outline and shadow."""
    style: etree._Element | None = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)
