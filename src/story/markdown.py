"""The deck as text: what the chat, the history and the e-mail read."""

from __future__ import annotations

from collections.abc import Sequence

from src.deck.fmt import number
from src.deck.spec import (
    BarChart,
    BubbleChart,
    Cell,
    ColumnChart,
    ContentSlide,
    CoverSlide,
    Deck,
    Fmt,
    HeatMap,
    LineChart,
    Marimekko,
    SummarySlide,
    Table,
    Visual,
    Waterfall,
)

_Rows = list[list[str]]


def write_deck(deck: Deck, *, data: bool = True) -> str:
    """The summary, then one section per page, under the number printed on it.

    ``data`` adds the figures of each chart.
    """
    parts = []
    for page, slide in enumerate(deck.slides, start=1):
        match slide:
            case CoverSlide():
                parts.append(slide.subtitle)
            case SummarySlide():
                parts.append(f"## Sumário executivo\n\n{write_summary(slide)}\n\n## Páginas")
            case ContentSlide():
                parts.append(f"### {page}. {slide.title}\n\n{write_content(slide, data=data)}")
    return "\n\n".join(parts)


def write_page(slide: ContentSlide | SummarySlide, *, data: bool = True) -> str:
    """One page on its own, as its reader will see it."""
    if isinstance(slide, SummarySlide):
        return write_summary(slide)
    return f"**{slide.title}**\n\n{write_content(slide, data=data)}"


def write_summary(slide: SummarySlide) -> str:
    blocks = "\n".join(f"- **{b.number}** {b.heading}. {b.text}" for b in slide.blocks)
    return f"**{slide.title}**\n\n{blocks}\n\n_{slide.source}_"


def write_content(slide: ContentSlide, *, data: bool = True) -> str:
    parts = []
    for exhibit in slide.exhibits:
        unit = f" ({exhibit.unit})" if exhibit.unit else ""
        parts.append(f"**{exhibit.title}**{unit}")
        if data:
            parts.append(_table(*_figures(exhibit.visual)))
        parts.extend(exhibit.text)
    if slide.panel:
        items = "\n".join(f"- **{item.heading}**: {item.text}" for item in slide.panel.items)
        parts.append(f"**{slide.panel.title}**\n\n{items}")
    parts.append(f"_{slide.source}_")
    return "\n\n".join(parts)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(cell.replace('|', '/') for cell in line)} |" for line in lines)


def _figures(visual: Visual) -> tuple[list[str], _Rows]:
    """Every number of a chart, printed the way the chart prints it."""
    match visual:
        case LineChart() | ColumnChart() | BarChart():
            header = ["", *(series.name for series in visual.series)]
            rows = [
                [name, *(_maybe(visual.fmt, series.values[index]) for series in visual.series)]
                for index, name in enumerate(visual.categories)
            ]
            if isinstance(visual, BarChart) and visual.side:
                header.append(visual.side.title)
                rows = [[*r, v] for r, v in zip(rows, visual.side.values, strict=True)]
            return header, rows
        case Waterfall():
            total = sum(step.value for step in visual.steps)
            steps = [[step.name, visual.fmt(step.value)] for step in visual.steps]
            return ["", "Variação"], [*steps, [visual.total, visual.fmt(total)]]
        case Marimekko():
            return ["", "Total", "Maiores participações"], [
                [
                    column.name,
                    visual.fmt(column.total),
                    ", ".join(
                        f"{part.name} {number(100 * part.value / column.total)}%"
                        for part in column.parts
                    ),
                ]
                for column in visual.columns
            ]
        case HeatMap():
            return ["", *visual.columns, visual.reference, *visual.extra], [
                [
                    row.name,
                    *(_maybe(visual.fmt, value) for value in row.values),
                    visual.fmt(row.reference),
                    *row.extra,
                ]
                for row in visual.rows
            ]
        case BubbleChart():
            points = [
                [p.name, visual.x_fmt(p.x), visual.y_fmt(p.y), visual.size_fmt(p.size)]
                for p in visual.points
            ]
            average = [visual.average_name, visual.x_fmt(visual.x_average)]
            average += [visual.y_fmt(visual.y_average), "–"]
            return ["", "Horizontal", "Vertical", "Tamanho"], [*points, average]
        case Table():
            cells = [[c.text if isinstance(c, Cell) else c for c in row] for row in visual.rows]
            return [column.title for column in visual.columns], cells


def _maybe(fmt: Fmt, value: float | None) -> str:
    return "–" if value is None else fmt(value)
