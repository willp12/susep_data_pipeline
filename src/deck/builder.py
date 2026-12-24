"""Turns a deck spec into an editable .pptx."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pptx.slide import SlideLayout

from src.deck import theme
from src.deck.blocks import draw_heatmap, draw_marimekko, draw_table
from src.deck.canvas import Canvas
from src.deck.charts import (
    draw_bars,
    draw_bubbles,
    draw_columns,
    draw_line,
    draw_waterfall,
)
from src.deck.fmt import NBSP, keep_together
from src.deck.metrics import Run, line_widths, parse, text_height, text_width
from src.deck.spec import (
    BarChart,
    BubbleChart,
    ColumnChart,
    ContentSlide,
    CoverSlide,
    Deck,
    Exhibit,
    HeatMap,
    LineChart,
    Marimekko,
    Panel,
    SummarySlide,
    Table,
    Visual,
    Waterfall,
)
from src.deck.template import SOURCE_IDX, TRACKER_IDX, new_template
from src.deck.theme import Box, Color

_TITLE_LINES = 2


def build_deck(deck: Deck, path: Path) -> list[str]:
    """Write the .pptx and return what doesn't fit, for the author to fix.

    A problem never stops the build: the text shrinks or overflows a little and
    the deck still comes out, because a late report is worse than a tight slide.
    """
    template = new_template()
    problems: list[str] = []
    for number, spec in enumerate(deck.slides, start=1):
        if isinstance(spec, CoverSlide):
            _cover(_new_canvas(template, template.cover, number, problems), spec)
            continue
        canvas = _new_canvas(template, template.content, number, problems)
        _frame(canvas, spec)
        if isinstance(spec, SummarySlide):
            _summary(canvas, spec)
        else:
            _content(canvas, spec)
    properties = template.file.core_properties
    properties.title = deck.title
    properties.author = "susep_data_pipeline"
    properties.language = "pt-BR"
    path.parent.mkdir(parents=True, exist_ok=True)
    template.file.save(str(path))
    return problems


def _new_canvas(template: Any, layout: SlideLayout, number: int, problems: list[str]) -> Canvas:
    return Canvas(template.file.slides.add_slide(layout), number, problems)


def _fill(placeholder: Any, text: str) -> None:
    placeholder.text_frame.text = text
    for paragraph in placeholder.text_frame.paragraphs:
        for run in paragraph.runs:
            run._r.get_or_add_rPr().set("lang", "pt-BR")


def _write_notes(canvas: Canvas, notes: str) -> None:
    if notes:
        canvas.slide.notes_slide.notes_text_frame.text = notes


# --- cover ---


def _cover(canvas: Canvas, spec: CoverSlide) -> None:
    title, subtitle = canvas.slide.placeholders
    _fill(title, spec.title)
    _fill(subtitle, spec.subtitle)
    if spec.bars:
        slot = (theme.SLIDE_W - 2 * theme.COVER_TITLE.x) / len(spec.bars)
        tallest = max(spec.bars)
        for index, value in enumerate(spec.bars):
            height = max(1.75 * value / tallest, 0.02)
            bar = Box(theme.COVER_TITLE.x + index * slot, 6.62 - height, slot * 0.62, height)
            last = index == len(spec.bars) - 1
            canvas.rect(bar, Color.ALERT if last else Color.DEEP, name="Barra da capa")
    if spec.caption:
        canvas.text(
            Box(theme.COVER_TITLE.x, 6.74, 11.7, 0.24),
            spec.caption,
            name="Legenda da capa",
            size=theme.SMALL_SIZE,
            color=Color.LIGHT,
        )
    _write_notes(canvas, spec.notes)


# --- body slides ---


def _frame(canvas: Canvas, spec: SummarySlide | ContentSlide) -> None:
    """Title, tracker, source and notes, the same on every slide but the cover."""
    holders = canvas.slide.placeholders
    _fill(holders[TRACKER_IDX], spec.tracker.upper())
    source = keep_together(spec.source)
    _fill(holders[SOURCE_IDX], source)
    canvas.check_height(
        "the source", [[Run(source)]], theme.FOOTER.w, theme.FOOTER.h, size=theme.SMALL_SIZE
    )
    _title(canvas, spec.title)
    _write_notes(canvas, spec.notes)


def _title(canvas: Canvas, text: str) -> None:
    text = keep_together(text)
    width = theme.TITLE.w
    size = theme.TITLE_SIZE
    lines = line_widths([Run(text)], width, size, serif=True)
    if len(lines) > _TITLE_LINES:
        excess = 1 - _TITLE_LINES * width / sum(lines)
        canvas.problem(
            f"the title takes {len(lines)} lines and the limit is {_TITLE_LINES}; "
            f"cut at least {max(round(excess * len(text)), 5)} characters"
        )
        while len(lines) > _TITLE_LINES and size > 16:
            size -= 2
            lines = line_widths([Run(text)], width, size, serif=True)
    if len(lines) > 1 and lines[-1] < 0.2 * width:
        # A lone word on the last line: bring a couple of others down with it.
        text = NBSP.join(text.rsplit(" ", 3))
    title = canvas.slide.shapes.title
    _fill(title, text)
    if size != theme.TITLE_SIZE:
        for run in title.text_frame.paragraphs[0].runs:
            run.font.size = round(size * 12700)


def _summary(canvas: Canvas, spec: SummarySlide) -> None:
    gap = 0.2
    top = theme.BODY.y + 0.14
    height = (theme.BODY.bottom - 0.05 - top - gap * (len(spec.blocks) - 1)) / len(spec.blocks)
    size = next(
        (
            size
            for size in (40.0, 36.0, 32.0, 28.0)
            if all(text_width(block.number, size, bold=True) <= 2.7 for block in spec.blocks)
        ),
        24.0,
    )
    for index, block in enumerate(spec.blocks):
        box = Box(theme.BODY.x, top + index * (height + gap), theme.BODY.w, height)
        canvas.rect(box, Color.PANEL, name="Bloco de mensagem")
        canvas.text(
            Box(box.x + 0.25, box.y, 2.8, height),
            block.number,
            name="Número",
            size=size,
            color=block.color,
            bold=True,
            anchor="middle",
        )
        canvas.text(
            Box(box.x + 3.15, box.y + 0.08, box.w - 3.4, height - 0.16),
            [[Run(run.text, bold=True, size=16) for run in parse(block.heading)], block.text],
            name="Mensagem",
            anchor="middle",
            gap=5,
        )


def _content(canvas: Canvas, spec: ContentSlide) -> None:
    body = theme.BODY
    if spec.panel:
        width = body.w - theme.PANEL_W - 0.3
        _exhibit(canvas, spec.exhibits[0], Box(body.x, body.y, width, body.h))
        _panel(
            canvas,
            spec.panel,
            Box(body.right - theme.PANEL_W, body.y + 0.08, theme.PANEL_W, body.h - 0.18),
        )
        return
    if len(spec.exhibits) == 1:
        _exhibit(canvas, spec.exhibits[0], body)
        return
    gutter = 0.6
    left = (body.w - gutter) * spec.split
    _exhibit(canvas, spec.exhibits[0], Box(body.x, body.y, left, body.h))
    right = Box(body.x + left + gutter, body.y, body.w - gutter - left, body.h)
    _exhibit(canvas, spec.exhibits[1], right)


def _exhibit(canvas: Canvas, spec: Exhibit, box: Box) -> None:
    heading = [[Run(run.text, bold=True, size=13) for run in parse(spec.title)]]
    if spec.unit:
        heading.append([Run(run.text, size=11, color=Color.MUTED) for run in parse(spec.unit)])
    heading_h = text_height(heading, box.w, 13, gap=1)
    canvas.text(
        Box(box.x, box.y, box.w, heading_h), heading, name="Título do gráfico", size=13, gap=1
    )
    top = box.y + heading_h + 0.12
    comment = [parse(text) for text in spec.text]
    comment_h = text_height(comment, box.w, theme.BODY_SIZE, gap=6) + 0.22 if comment else 0.0
    area = Box(box.x, top, box.w, box.bottom - top - comment_h)
    if area.h < 1.5:
        canvas.problem("the text under the chart leaves no room for it; shorten the text")
        area = Box(box.x, top, box.w, 1.5)
    bottom = _visual(canvas, spec.visual, area, alt=f"{spec.title} ({spec.unit})")
    if comment:
        canvas.text(
            Box(box.x, bottom + 0.2, box.w, comment_h - 0.2), comment, name="Comentário", gap=6
        )


def _visual(canvas: Canvas, visual: Visual, box: Box, *, alt: str) -> float:
    """Draw a chart or table and return where it ends."""
    match visual:
        case Table():
            return draw_table(canvas, visual, box)
        case HeatMap():
            return draw_heatmap(canvas, visual, box)
        case BarChart():
            return draw_bars(canvas, visual, box, alt)
        case LineChart():
            draw_line(canvas, visual, box, alt)
        case ColumnChart():
            draw_columns(canvas, visual, box, alt)
        case Waterfall():
            draw_waterfall(canvas, visual, box, alt)
        case Marimekko():
            draw_marimekko(canvas, visual, box)
        case BubbleChart():
            draw_bubbles(canvas, visual, box, alt)
    return box.bottom


def _panel(canvas: Canvas, spec: Panel, box: Box) -> None:
    """The reading of the chart: short headings with a sentence or two each."""
    canvas.rect(box, Color.PANEL, name="Painel de leitura")
    inner = Box(box.x + 0.22, box.y + 0.17, box.w - 0.44, box.h - 0.3)
    canvas.text(
        Box(inner.x, inner.y, inner.w, 0.22),
        spec.title.upper(),
        name="Cabeçalho do painel",
        size=12,
        color=Color.PRIMARY,
        bold=True,
    )
    top = inner.y + 0.33
    room = inner.bottom - top
    items = [
        [[Run(run.text, bold=True) for run in parse(item.heading)], parse(item.text)]
        for item in spec.items
    ]
    for size in (14.0, 13.0, 12.0, 11.0):
        heights = [text_height(item, inner.w, size, gap=3) for item in items]
        slack = (room - sum(heights)) / len(items)
        if slack >= 0.2:
            break
    else:
        cut = 100 * (1 - (room - 0.2 * len(items)) / sum(heights))
        canvas.problem(f"the side panel is too long, cut about {cut:.0f}% of its text")
        slack = max(slack, 0.08)
    y = top
    for item, height in zip(items, heights, strict=True):
        canvas.rule(inner.x, y, inner.w)
        canvas.text(
            Box(inner.x, y + min(0.15, slack / 2), inner.w, height + 0.02),
            item,
            name="Leitura",
            size=size,
            gap=3,
        )
        y += height + slack
