"""Exhibits PowerPoint has no chart for, built from tables and shapes.

They stay editable: a Marimekko is a set of named rectangles, and the heat map
and the text table are real tables.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from pptx.enum.text import MSO_ANCHOR
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn

from src.deck import theme
from src.deck.canvas import ALIGN, Align, Canvas, fill_with, write_runs
from src.deck.fmt import MINUS, number
from src.deck.metrics import (
    Paragraph,
    Run,
    line_widths,
    parse,
    text_height,
    text_width,
    widest_word,
)
from src.deck.spec import Cell, HeatMap, Marimekko, MekkoColumn, Table
from src.deck.template import emu
from src.deck.theme import Box, Color, text_on, xml_slot

_PLAIN_TABLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # "No Style, No Grid"
_CELL_PAD = 0.06
_AFTER_FIGURES = 0.22  # keeps a text column off the figures at its left
_LEAST_AIR = 0.06  # above and below the text of a row, together


# --- tables ---


@dataclass(frozen=True)
class _Style:
    """How one table cell looks."""

    size: float
    color: Color = Color.INK
    bold: bool = False
    align: Align = "left"
    fill: Color | str | None = None
    border: Color | None = Color.CONTEXT


def _add_table(canvas: Canvas, box: Box, widths: Sequence[float], heights: Sequence[float]) -> Any:
    frame = canvas.slide.shapes.add_table(
        len(heights), len(widths), emu(box.x), emu(box.y), emu(sum(widths)), emu(sum(heights))
    )
    frame.name = "Tabela"
    table = frame.table
    properties = table._tbl.tblPr
    properties.set("bandRow", "0")
    properties.find(qn("a:tableStyleId")).text = _PLAIN_TABLE
    for column, width in zip(table.columns, widths, strict=True):
        column.width = emu(width)
    for row, height in zip(table.rows, heights, strict=True):
        row.height = emu(height)
    return table


def _write_cell(cell: Any, text: Paragraph, style: _Style, *, pad: float = _CELL_PAD) -> None:
    cell.margin_left = emu(pad)
    cell.margin_right = emu(_CELL_PAD)
    cell.margin_top = cell.margin_bottom = emu(_LEAST_AIR / 2)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = cell.text_frame.paragraphs[0]
    paragraph.alignment = ALIGN[style.align]
    write_runs(paragraph, text, size=style.size, color=style.color, bold=style.bold)
    if style.fill:
        fill_with(cell, style.fill)
    if style.border:
        width = 12700 if style.border is Color.TITLE else 6350
        cell._tc.get_or_add_tcPr().insert(
            0,
            parse_xml(
                f'<a:lnB {nsdecls("a")} w="{width}"><a:solidFill>'
                f'<a:schemeClr val="{xml_slot(style.border)}"/></a:solidFill></a:lnB>'
            ),
        )


def draw_table(canvas: Canvas, spec: Table, box: Box) -> float:
    """Draw a text table and return where it ends.

    The type shrinks a little, and then the rows get tighter, before the table is
    declared too long. Spare height goes to the rows, up to a point: a stretched
    table looks empty.
    """
    share = box.w / sum(column.width for column in spec.columns)
    widths = [column.width * share for column in spec.columns]
    cells = [[cell if isinstance(cell, Cell) else Cell(text=cell) for cell in r] for r in spec.rows]
    rows = [[parse(cell.text) for cell in row] for row in cells]
    header: list[Paragraph] = [[Run(column.title, bold=True)] for column in spec.columns]

    after_figures = [
        before.numeric and not column.numeric for before, column in pairwise(spec.columns)
    ]
    pads = [0.0, *(_AFTER_FIGURES if after else _CELL_PAD for after in after_figures)]
    inner = [width - pad - _CELL_PAD for width, pad in zip(widths, pads, strict=True)]

    def needed(row: Sequence[Paragraph], size: float, air: float) -> float:
        return max(text_height([text], w, size) for text, w in zip(row, inner, strict=True)) + air

    def broken_words(size: float) -> list[str]:
        return [
            word
            for points, group in ((size - 1, [header]), (size, rows))
            for row in group
            for text, width in zip(row, inner, strict=True)
            for run in text
            for word in run.text.split(" ")
            if len(line_widths([Run(word, bold=run.bold)], width, points)) > 1
        ]

    for size, air in ((14.0, 0.12), (13.0, 0.12), (12.0, 0.12), (11.0, 0.12), (11.0, _LEAST_AIR)):
        heights = [needed(header, size - 1, air), *(needed(row, size, air) for row in rows)]
        if sum(heights) <= box.h and not broken_words(size):
            break
    else:
        if broken := broken_words(size):
            canvas.problem(f'"{broken[0]}" is wider than its table column; widen it or shorten')
        if sum(heights) > box.h:
            cut = 100 * (1 - box.h / sum(heights))
            canvas.problem(f"the table is too long, cut about {cut:.0f}% of its text or rows")
    spare = max(box.h - sum(heights), 0.0) / len(rows)
    heights = [heights[0], *(height + min(spare, 0.35) for height in heights[1:])]

    table = _add_table(canvas, box, widths, heights)
    aligns: list[Align] = ["right" if column.numeric else "left" for column in spec.columns]
    for column, text in enumerate(header):
        style = _Style(size - 1, Color.MUTED, align=aligns[column], border=Color.TITLE)
        _write_cell(table.cell(0, column), text, style, pad=pads[column])
    for index, row in enumerate(rows, start=1):
        for column, text in enumerate(row):
            cell = cells[index - 1][column]
            color = cell.color or (text_on(cell.fill) if cell.fill else Color.INK)
            style = _Style(size, color, align=aligns[column], fill=cell.fill)
            _write_cell(table.cell(index, column), text, style, pad=pads[column])
    return box.y + sum(heights)


# --- heat map ---


def draw_heatmap(canvas: Canvas, spec: HeatMap, box: Box) -> float:
    """Draw the coloured table and its scale, and return where they end."""
    names_w = max(text_width(row.name, 13, bold=True) for row in spec.rows) + 0.15
    extras = [spec.reference, *spec.extra]
    extra_w = [
        max(
            text_width(title, 11, bold=True),
            *(text_width(text, 12, bold=True) for text in _extra_column(spec, index)),
        )
        + 0.2
        for index, title in enumerate(extras)
    ]
    cell_w = min((box.w - names_w - sum(extra_w)) / len(spec.columns), 0.9)
    if any(text_width(name, 11, bold=True) > cell_w - 0.04 for name in spec.columns):
        canvas.problem("the heat map has too many columns for their names; use fewer periods")
    row_h = min((box.h - 0.36 - 0.55) / len(spec.rows), 0.46)
    widths = [names_w, *([cell_w] * len(spec.columns)), *extra_w]
    table = _add_table(canvas, box, widths, [0.36, *([row_h] * len(spec.rows))])

    for column, title in enumerate(["", *spec.columns, *extras]):
        style = _Style(11, Color.MUTED, bold=True, align="center", border=Color.TITLE)
        _write_cell(
            table.cell(0, column), [Run(title)], style, pad=0.0 if column == 0 else _CELL_PAD
        )
    last = len(spec.columns)
    for index, row in enumerate(spec.rows, start=1):
        _write_cell(
            table.cell(index, 0), [Run(row.name)], _Style(13, bold=True, border=None), pad=0.0
        )
        for column, value in enumerate(row.values, start=1):
            fill = heat(None if value is None else value - row.reference, spec)
            style = _Style(
                12, text_over(fill), bold=column == last, align="center", fill=fill, border=None
            )
            text = "" if value is None else spec.fmt(value)
            _write_cell(table.cell(index, column), [Run(text)], style)
        for column, text in enumerate([spec.fmt(row.reference), *row.extra], start=last + 1):
            style = _Style(12, Color.MUTED, align="center", border=None)
            _write_cell(table.cell(index, column), parse(text), style)

    bottom = box.y + 0.36 + row_h * len(spec.rows)
    _draw_heat_scale(canvas, spec, box.x + sum(widths), bottom + 0.14)
    return bottom + 0.55


def _extra_column(spec: HeatMap, index: int) -> list[str]:
    if index == 0:
        return [spec.fmt(row.reference) for row in spec.rows]
    return [row.extra[index - 1] for row in spec.rows]


_NEUTRAL = (0.953, 0.961, 0.965)


def heat(distance: float | None, spec: HeatMap) -> str:
    """Colour of a cell, in hex: the further from the reference, the stronger.

    Blended by hand because PowerPoint's own tints of the blue come out cyan.
    """
    strength = 0.0
    if distance is not None and abs(distance) >= 0.1 * spec.full_color_at:
        strength = 0.1 + 0.8 * min(abs(distance) / spec.full_color_at, 1.0)
    worse = ((distance or 0.0) > 0) == spec.higher_is_worse
    target = theme.rgb(Color.ALERT if worse else Color.PRIMARY)
    blend = (base + (end - base) * strength for base, end in zip(_NEUTRAL, target, strict=True))
    return "".join(f"{round(channel * 255):02X}" for channel in blend)


def text_over(fill: str) -> Color:
    """White or dark text, whichever has more contrast with the fill."""
    background = _luminance(*(int(fill[i : i + 2], 16) / 255 for i in (0, 2, 4))) + 0.05
    on_white, on_ink = 1.05 / background, background / (_luminance(*theme.rgb(Color.INK)) + 0.05)
    return Color.WHITE if on_white > on_ink else Color.INK


def _luminance(*channels: float) -> float:
    """Relative luminance of a colour, as WCAG defines it."""
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _draw_heat_scale(canvas: Canvas, spec: HeatMap, right: float, y: float) -> None:
    steps = (-1.0, -0.5, 0.0, 0.5, 1.0)
    width = 0.5
    x = right - width * len(steps)
    for index, step in enumerate(steps):
        box = Box(x + index * width, y, width - 0.03, 0.16)
        canvas.rect(box, heat(step * spec.full_color_at, spec), name="Escala de cor")
    limit = number(spec.full_color_at)
    captions: tuple[tuple[str, Align], ...] = (
        (f"{MINUS}{limit} {spec.scale_unit}", "left"),
        (f"+{limit}", "right"),
    )
    for text, align in captions:
        canvas.text(
            Box(x, y + 0.2, right - x, 0.19),
            text,
            name="Escala de cor",
            size=theme.SMALL_SIZE,
            color=Color.MUTED,
            align=align,
        )


# --- marimekko ---

_GAP = 0.045
_HEAD_H = 0.6
_SMALLEST_SHARE = 6  # % of a column; below this a part joins the rest


def column_width(name: str) -> float:
    """Width a Marimekko column needs to carry its name."""
    return widest_word(name, theme.CHART_SIZE, bold=True) + 0.05 + _GAP


def draw_marimekko(canvas: Canvas, spec: Marimekko, box: Box) -> None:
    """Width = size of each market; height = share of each player in it."""
    total = sum(column.total for column in spec.columns)
    widths = [max(box.w * column.total / total - _GAP, 0.05) for column in spec.columns]
    needed = [column_width(column.name) - _GAP for column in spec.columns]
    x = box.x
    for index, column in enumerate(spec.columns):
        head = Box(x, box.y, widths[index], _HEAD_H)
        align: Align = "left"
        missing = needed[index] - head.w
        if missing > 0:
            # The last name can lean over its neighbour, if there's room there.
            is_last = index == len(widths) - 1
            if is_last and needed[index - 1] + missing + 0.08 <= widths[index - 1]:
                head = Box(head.x - missing, head.y, needed[index], head.h)
                align = "right"
            else:
                canvas.problem(f'column "{column.name}" is too narrow for its name; merge it')
        if missing <= 0 or align == "right":
            canvas.text(
                head,
                [
                    [Run(column.name, bold=True)],
                    [Run(spec.fmt(column.total), size=theme.SMALL_SIZE, color=Color.MUTED)],
                ],
                name="Coluna",
                size=theme.CHART_SIZE,
                align=align,
                anchor="bottom",
            )
        body = Box(x, box.y + _HEAD_H + 0.04, widths[index], box.h - _HEAD_H - 0.04)
        _draw_mekko_column(canvas, spec, column, body)
        x += widths[index] + _GAP


def _draw_mekko_column(canvas: Canvas, spec: Marimekko, column: MekkoColumn, box: Box) -> None:
    """The leaders, each with its name, and the rest. A follower whose name doesn't fit
    joins the rest; a column that can't name its leader says nothing."""
    first = Color.ALERT if column.highlight else Color.DEEP
    size = 12.0 if box.w > 1.3 else 10.0
    y, rest = box.y, 100.0
    for part, fill in zip(column.parts, (first, Color.PRIMARY, Color.LIGHT), strict=False):
        share = 100 * part.value / column.total
        area = Box(box.x, y, box.w, box.h * share / 100 - 0.035)
        label = _part_label(area, part.name, share, size)
        if share < _SMALLEST_SHARE or not label:
            break
        canvas.rect(area, fill, name=f"{column.name}: {part.name} {number(share)}%")
        _write_label(canvas, area, label, text_on(fill))
        y += box.h * share / 100
        rest -= share
    if column.parts and rest == 100:
        canvas.problem(
            f'no room in column "{column.name}" for the name {column.parts[0].name}; '
            "merge the column or shorten the name"
        )
    if rest > 0.5:
        area = Box(box.x, y, box.w, box.bottom - y)
        canvas.rect(area, Color.PANEL, name=f"{column.name}: {spec.rest} {number(rest)}%")
        label = _part_label(area, spec.rest, rest, size)
        if rest < 100 and label:
            _write_label(canvas, area, label, Color.INK)


def _part_label(
    area: Box, name: str, share: float, size: float
) -> tuple[list[Paragraph], float] | None:
    """Name and share on one line or two, a little smaller if needed. None if nothing fits."""
    figure = f"{number(share)}%"
    options: tuple[list[Paragraph], ...] = (
        [[Run(f"{name} "), Run(figure, bold=True)]],
        [[Run(name)], [Run(figure, bold=True)]],
    )
    inner = _inside(area)
    # Only the smaller text may take a little more than the height: its letters still fit.
    for smaller, slack in ((size, 0.0), (theme.SMALL_SIZE, 0.03)):
        for lines in options:
            widest = max(sum(text_width(r.text, smaller, bold=True) for r in ln) for ln in lines)
            if widest <= inner.w and text_height(lines, inner.w, smaller) <= inner.h + slack:
                return lines, smaller
    return None


def _write_label(
    canvas: Canvas, area: Box, label: tuple[list[Paragraph], float], color: Color
) -> None:
    lines, size = label
    canvas.text(_inside(area), lines, name="Rótulo", size=size, color=color, anchor="middle")


def _inside(area: Box) -> Box:
    return Box(area.x + 0.06, area.y, area.w - 0.08, area.h)
