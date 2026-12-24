"""Charts PowerPoint has natively: line, column, bar, waterfall and bubble.

Each function draws one spec inside a box. The rules are the same everywhere:
bars start at zero, figures sit next to the marks instead of on an axis, and
only what carries the message gets a strong colour.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Any

from pptx.chart.chart import Chart
from pptx.chart.data import BubbleChartData, CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_MARKER_STYLE, XL_TICK_LABEL_POSITION, XL_TICK_MARK
from pptx.enum.dml import MSO_LINE
from pptx.util import Pt

from src.deck import theme
from src.deck.canvas import Canvas
from src.deck.fmt import axis_code, number
from src.deck.metrics import line_widths, parse, text_width, widest_word
from src.deck.native import (
    Label,
    Scale,
    add_chart,
    hide_values,
    name_categories,
    nice_scale,
    paint,
    paint_bar,
    prepare_bars,
    set_range,
    spread,
    style_categories,
    style_values,
    write_labels,
)
from src.deck.spec import BarChart, BubbleChart, ColumnChart, LineChart, Series, Waterfall
from src.deck.theme import SERIES_ORDER, SLOT, Box, Color, text_on

_LABEL_SIZE = 12.0
_LINE_H = 0.2  # one line of chart label
_NAMES_H = 0.3  # category names under the plot
_NAMES_MARGIN = 0.32  # and beside it, for horizontal bars
_SMALLEST_NAME = 9.0  # points
_LABELS_SERIES = "(posição dos rótulos)"


def _colors(series: Sequence[Series]) -> list[Color]:
    """Colour of each series: its own, or the next one nobody chose."""
    chosen = {item.color for item in series}
    free = iter([color for color in SERIES_ORDER if color not in chosen] + list(SERIES_ORDER))
    return [item.color or next(free) for item in series]


def _with_room(low: float, high: float, length: float, before: float, after: float) -> Scale:
    """Axis range that leaves ``before`` and ``after`` inches free beyond the data."""
    per_inch = ((high - low) or 1.0) / (length - before - after)
    return Scale(low - before * per_inch, high + after * per_inch, step=1.0)


def draw_legend(canvas: Canvas, items: Sequence[tuple[str, Color]], box: Box) -> float:
    """Colour keys in a row at the top of ``box``. Returns the height taken."""
    x, y = box.x, box.y
    for name, color in items:
        width = 0.23 + text_width(name, theme.CHART_SIZE) + 0.3
        if x > box.x and x + width - 0.3 > box.right:
            x, y = box.x, y + 0.24
        canvas.rect(Box(x, y + 0.03, 0.15, 0.15), color, name="Legenda")
        canvas.text(
            Box(x + 0.23, y, width - 0.2, 0.21),
            name,
            name="Legenda",
            size=theme.CHART_SIZE,
        )
        x += width
    return y - box.y + 0.34


# --- line ---


def draw_line(canvas: Canvas, spec: LineChart, box: Box, alt: str) -> None:
    ends = [_line_end(spec, series) for series in spec.series]
    end_w = max(
        text_width(line, _LABEL_SIZE, bold=True) for _, text in ends for line in text.split("\n")
    )
    plot_h = box.h - 0.1 - _NAMES_H
    slot = (box.w - 0.5 - end_w) / len(spec.categories)  # about what the names leave
    comments = _comments(spec, slot, plot_h)
    scale = _line_scale(spec, comments, plot_h)
    ticks = [number(value, scale.decimals) + spec.fmt.suffix for value in scale.ticks]
    left = max(text_width(tick, theme.SMALL_SIZE) for tick in ticks) + 0.12
    # The last point sits half a slot inside the plot, and its label starts there.
    half_slot = (box.w - left - end_w) / len(spec.categories) / 2
    right = max(end_w + 0.2 - half_slot, 0.05)
    plot = Box(box.x + left, box.y + 0.1, box.w - left - right, plot_h)

    every = _names_apart(spec.categories, plot.w)
    data = CategoryChartData(number_format="General")
    data.categories = spec.categories
    for series in spec.series:
        data.add_series(series.name, series.values)
    if every > 1:
        data.add_series(_LABELS_SERIES, [scale.low] * len(spec.categories))
    chart = add_chart(canvas, XL_CHART_TYPE.LINE_MARKERS, data, box, plot, alt=alt)
    style_values(chart, scale, spec.fmt)
    style_categories(chart)
    name_categories(chart)
    if every > 1:
        _name_some(chart, spec.categories, every, frame=box)

    centers = [
        plot.y + plot.h * (1 - scale.share(series.values[last] or 0.0))
        for series, (last, _) in zip(spec.series, ends, strict=True)
    ]
    heights = [_LINE_H * (text.count("\n") + 1) for _, text in ends]
    settled = spread(centers, heights, top=plot.y - 0.1, bottom=plot.bottom + 0.05)
    crowded = len(spec.categories) > 16
    colors = _colors(spec.series)
    for index, (series, drawn) in enumerate(zip(spec.series, chart.plots[0].series, strict=False)):
        color = colors[index]
        last, text = ends[index]
        drawn.smooth = False
        drawn.format.line.color.theme_color = SLOT[color]
        drawn.format.line.width = Pt(2.5)
        _mark(drawn.marker, None if crowded else color)
        if crowded:
            _mark(drawn.points[last].marker, color)
        labels = {c.index: c.label for c in comments if c.series is series}
        labels[last] = Label(
            text, "r", size=_LABEL_SIZE, bold=True, down=settled[index] - centers[index]
        )
        write_labels(drawn, labels, chart=box)


def _line_end(spec: LineChart, series: Series) -> tuple[int, str]:
    """Index of the last point with a value, and the label that names the line there."""
    last = max(index for index, value in enumerate(series.values) if value is not None)
    figure = spec.fmt(series.values[last] or 0.0)
    if len(spec.series) == 1:
        return last, figure
    one_line = f"{series.name} {figure}"
    fits = text_width(one_line, _LABEL_SIZE, bold=True) <= 1.45
    return last, one_line if fits else f"{series.name}\n{figure}"


_COMMENT_GAP = 0.08  # between a point and the comment on it


@dataclass(frozen=True)
class _Comment:
    """A comment on the side of its point where it reads better."""

    series: Series
    index: int
    value: float
    label: Label

    @property
    def height(self) -> float:
        return _LINE_H * (self.label.text.count("\n") + 1)


def _comments(spec: LineChart, slot: float, plot_h: float) -> list[_Comment]:
    """Each comment goes above its point, or below if the lines cross it less there."""
    scale = _plain_scale(spec)
    comments = []
    for callout in spec.callouts:
        series = next(series for series in spec.series if series.name == callout.series)
        index = spec.categories.index(callout.category)
        value = series.values[index]
        if value is None:
            continue
        text = "\n".join(filter(None, (spec.fmt(value), callout.text)))
        height = _LINE_H * (text.count("\n") + 1)
        half = max(text_width(line, theme.CHART_SIZE) for line in text.split("\n")) / 2 / slot
        point = plot_h * (1 - scale.share(value))
        # Where the lines pass across the width of the text, in inches from the top.
        passes = [
            plot_h * (1 - scale.share(level))
            for line, step in product(spec.series, range(-20, 21))
            if (level := _level(line.values, index + half * step / 20)) is not None
        ]
        above, below = (
            sum(top <= height_there <= top + height for height_there in passes)
            for top in (point - _COMMENT_GAP - height, point + _COMMENT_GAP)
        )
        comments.append(_Comment(series, index, value, Label(text, "b" if below < above else "t")))
    return comments


def _level(values: Sequence[float | None], position: float) -> float | None:
    """The value of a line between two of its points. None outside it, or in a gap."""
    before = math.floor(position)
    after = math.ceil(position)
    if before < 0 or after >= len(values):
        return None
    start, end = values[before], values[after]
    return None if start is None or end is None else start + (end - start) * (position - before)


def _plain_scale(spec: LineChart) -> Scale:
    values = [value for series in spec.series for value in series.values if value is not None]
    return nice_scale(min(values), max(values), zero=spec.zero_based)


def _line_scale(spec: LineChart, comments: Sequence[_Comment], plot_h: float) -> Scale:
    """Nice limits, widened until the comments on the points fit inside the plot."""
    scale = _plain_scale(spec)
    for comment in comments:
        needed = comment.height + _COMMENT_GAP
        if comment.label.place == "b":
            while scale.share(comment.value) * plot_h < needed:
                scale = Scale(scale.low - scale.step, scale.high, scale.step)
        else:
            while (1 - scale.share(comment.value)) * plot_h < needed:
                scale = Scale(scale.low, scale.high + scale.step, scale.step)
    return scale


def _mark(marker: Any, color: Color | None) -> None:
    if color is None:
        marker.style = XL_MARKER_STYLE.NONE
        return
    marker.style = XL_MARKER_STYLE.CIRCLE
    marker.size = 7
    fmt = marker.format
    fmt.fill.solid()
    fmt.fill.fore_color.theme_color = SLOT[color]
    fmt.line.color.theme_color = SLOT[Color.WHITE]


def _names_size(
    names: Sequence[str], slot: float, measure: Callable[[str, float], float]
) -> float | None:
    """The largest type in which every name fits under its column, if there is one."""
    room = min(slot - 0.06, slot * 0.94)  # tighter than this, LibreOffice breaks the words
    sizes = (theme.CHART_SIZE, 10.0, _SMALLEST_NAME)
    return next((s for s in sizes if all(measure(name, s) <= room for name in names)), None)


def _names_apart(names: Sequence[str], width: float) -> int:
    """How many periods from one printed name to the next, so that they don't collide."""
    slot = width / len(names)
    needed = max(text_width(name, theme.CHART_SIZE) for name in names) + 0.08
    # Steps that fall on the same months, or quarters, every year.
    return next((step for step in (1, 2, 4, 6, 12, 24) if step * slot >= needed), len(names))


def _name_some(chart: Chart, names: Sequence[str], every: int, *, frame: Box) -> None:
    """Name one period in ``every``, counting back from the last one.

    LibreOffice ignores the axis setting for this and breaks every name into
    pieces, so the names hang from an invisible line along the axis.
    """
    chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.NONE
    holder = chart.plots[0].series[-1]
    holder.smooth = False
    holder.format.line.fill.background()
    _mark(holder.marker, None)
    labels = {index: Label(names[index], "b") for index in range(len(names) - 1, -1, -every)}
    write_labels(holder, labels, chart=frame)


# --- column and bar ---


@dataclass(frozen=True)
class _Bars:
    """What columns and horizontal bars have in common."""

    spec: ColumnChart | BarChart

    @property
    def stacked(self) -> bool:
        return len(self.spec.series) > 1

    @property
    def colors(self) -> list[Color]:
        return _colors(self.spec.series)

    @property
    def totals(self) -> list[float]:
        columns = zip(*(series.values for series in self.spec.series), strict=True)
        return [sum(value or 0.0 for value in column) for column in columns]

    @property
    def shares(self) -> bool:
        """Whether every bar adds up to 100%, which makes printing the totals noise."""
        whole = all(abs(total - 100) < 0.05 for total in self.totals)
        return self.stacked and self.spec.fmt.suffix == "%" and whole

    @property
    def low(self) -> float:
        return min(0.0, *(self._stack(index, -1) for index in range(len(self.spec.categories))))

    @property
    def high(self) -> float:
        return max(0.0, *(self._stack(index, 1) for index in range(len(self.spec.categories))))

    def _stack(self, index: int, sign: int) -> float:
        values = (series.values[index] or 0.0 for series in self.spec.series)
        return sum(value for value in values if value * sign > 0)

    def legend(self) -> list[tuple[str, Color]]:
        names = (series.name for series in self.spec.series)
        return list(zip(names, self.colors, strict=True))

    def data(self, scale: Scale) -> CategoryChartData:
        data = CategoryChartData(number_format="General")
        data.categories = self.spec.categories
        for series in self.spec.series:
            data.add_series(series.name, series.values)
        if self.stacked:
            # Stacked bars can't have a label outside the end, so an invisible
            # segment after the last one holds the total.
            data.add_series(_LABELS_SERIES, [(scale.high - scale.low) * 0.05] * len(self.totals))
        return data

    def paint(self, chart: Chart) -> None:
        drawn = chart.plots[0].series
        for series, color in zip(drawn, self.colors, strict=False):
            paint(series, color)
        if self.stacked:
            paint(drawn[len(self.colors)], None)
        elif self.spec.highlight:
            paint(drawn[0], Color.CONTEXT)
            for point, name in enumerate(self.spec.categories):
                if name in self.spec.highlight:
                    paint_bar(drawn[0], point, self.colors[0])

    def label(self, chart: Chart, totals: dict[int, Label], *, frame: Box) -> None:
        series = chart.plots[0].series[len(self.spec.series) if self.stacked else 0]
        write_labels(series, {} if self.shares else totals, chart=frame)

    def label_segments(
        self,
        chart: Chart,
        scale: Scale,
        *,
        length: float,
        across: float,
        vertical: bool,
        frame: Box,
    ) -> None:
        """Print the figure inside every segment that has room for it."""
        for index, series in enumerate(self.spec.series):
            color = text_on(self.colors[index])
            labels = {}
            for point, value in enumerate(series.values):
                if not value:
                    continue
                text = self.spec.fmt(value)
                along = abs(value) / (scale.high - scale.low) * length
                text_w = text_width(text, theme.CHART_SIZE) + 0.08
                room = (across, along) if vertical else (along, across)
                if text_w <= room[0] and room[1] >= _LINE_H:
                    labels[point] = Label(text, "ctr", color=color)
            write_labels(chart.plots[0].series[index], labels, chart=frame)


def draw_columns(canvas: Canvas, spec: ColumnChart, box: Box, alt: str) -> None:
    bars = _Bars(spec)
    top = box.y + (draw_legend(canvas, bars.legend(), box) if bars.stacked else 0.0)
    plot = Box(box.x, top, box.w, box.bottom - top - _NAMES_H)
    low, high = bars.low, bars.high
    room = _LINE_H + 0.08
    scale = _with_room(low, high, plot.h, room if low < 0 else 0.0, room if high > 0 else 0.0)
    slot = plot.w / len(spec.categories)
    thickness = min(slot * 0.68, 0.95)

    kind = XL_CHART_TYPE.COLUMN_STACKED if bars.stacked else XL_CHART_TYPE.COLUMN_CLUSTERED
    frame = Box(box.x, top, box.w, box.bottom - top)
    chart = add_chart(canvas, kind, bars.data(scale), frame, plot, alt=alt)
    prepare_bars(chart, slot=slot, thickness=thickness, stacked=bars.stacked)
    hide_values(chart, scale)
    size = _names_size(spec.categories, slot, text_width)
    if not size:
        canvas.problem(
            f"{len(spec.categories)} columns leave no room for their names; "
            "use a line, fewer periods or horizontal bars"
        )
    style_categories(chart, size=size or _SMALLEST_NAME)
    name_categories(chart)
    bars.paint(chart)
    if bars.stacked:
        bars.label_segments(
            chart, scale, length=plot.h, across=thickness, vertical=True, frame=frame
        )

    texts = [spec.fmt(total) for total in bars.totals]
    place = "inBase" if bars.stacked else "outEnd"
    labels = {
        index: Label(texts[index], place, bold=True)
        for index in _labels_that_fit(spec, bars.totals, texts, slot)
    }
    bars.label(chart, labels, frame=frame)


def _labels_that_fit(
    spec: ColumnChart, totals: Sequence[float], texts: Sequence[str], slot: float
) -> list[int]:
    """Every column if there's room; otherwise the ones a reader looks for first."""
    width = max(text_width(text, theme.CHART_SIZE, bold=True) for text in texts) + 0.08
    count = len(texts)
    if width <= slot:
        return list(range(count))
    highlighted = [spec.categories.index(name) for name in spec.highlight]
    wanted = [count - 1, *highlighted, totals.index(max(totals)), 0, totals.index(min(totals))]
    chosen: list[int] = []
    for index in wanted:
        if all(abs(index - other) * slot >= width for other in chosen):
            chosen.append(index)
    return chosen


def draw_bars(canvas: Canvas, spec: BarChart, box: Box, alt: str) -> float:
    """Draw the bars and return where they end: a few bars don't stretch to fill the box."""
    bars = _Bars(spec)
    top = box.y
    if bars.stacked:
        top += draw_legend(canvas, bars.legend(), box)
    if spec.side:
        top = max(top, box.y + 0.42)
    # PowerPoint wraps a name well before it touches the bars, hence the margin.
    widest_name = max(text_width(name, _LABEL_SIZE) for name in spec.categories) + 0.02
    names_w = min(widest_name + _NAMES_MARGIN, 0.42 * box.w)
    side_w = 1.0 if spec.side else 0.0
    row = min((box.bottom - top) / len(spec.categories), 0.62)
    frame = Box(box.x, top, box.w - side_w, row * len(spec.categories))
    plot = Box(box.x + names_w, top, frame.w - names_w, frame.h)
    for name in spec.categories:
        lines = len(line_widths(parse(name), names_w - _NAMES_MARGIN, _LABEL_SIZE))
        if lines * _LINE_H > row:
            canvas.problem(f'category "{name}" is too long for its row; use a shorter name')

    texts = [spec.fmt(total) for total in bars.totals]
    room = max(text_width(text, _LABEL_SIZE, bold=True) for text in texts) + 0.15
    low, high = bars.low, bars.high
    scale = _with_room(low, high, plot.w, room if low < 0 else 0.0, room if high > 0 else 0.0)
    thickness = min(row * 0.68, 0.42)
    kind = XL_CHART_TYPE.BAR_STACKED if bars.stacked else XL_CHART_TYPE.BAR_CLUSTERED
    chart = add_chart(canvas, kind, bars.data(scale), frame, plot, alt=alt)
    prepare_bars(chart, slot=row, thickness=thickness, stacked=bars.stacked)
    hide_values(chart, scale)
    style_categories(chart, size=_LABEL_SIZE, line=low < 0)
    name_categories(chart)
    chart.category_axis.reverse_order = True
    bars.paint(chart)
    if bars.stacked:
        bars.label_segments(
            chart, scale, length=plot.w, across=thickness, vertical=False, frame=frame
        )
    place = "inBase" if bars.stacked else "outEnd"
    labels = {
        index: Label(text, place, size=_LABEL_SIZE, bold=True) for index, text in enumerate(texts)
    }
    bars.label(chart, labels, frame=frame)

    if spec.side:
        side = Box(box.right - side_w, box.y, side_w, top - box.y)
        canvas.text(
            side,
            spec.side.title,
            name="Título da coluna lateral",
            size=theme.SMALL_SIZE,
            color=Color.MUTED,
            align="center",
        )
        for index, text in enumerate(spec.side.values):
            canvas.text(
                Box(side.x, top + index * row, side_w, row),
                text,
                name="Coluna lateral",
                size=_LABEL_SIZE,
                align="center",
                anchor="middle",
            )
    return frame.bottom


# --- waterfall ---


def draw_waterfall(canvas: Canvas, spec: Waterfall, box: Box, alt: str) -> None:
    names = [step.name for step in spec.steps] + [spec.total]
    changes = [step.value for step in spec.steps]
    colors = [
        step.color or (Color.PRIMARY if step.value >= 0 else Color.ALERT) for step in spec.steps
    ] + [Color.TITLE]
    ends = [sum(changes[: index + 1]) for index in range(len(changes))]
    spans = [
        *(tuple(sorted((end - change, end))) for change, end in zip(changes, ends, strict=True)),
        tuple(sorted((0.0, ends[-1]))),
    ]
    sunk = [high <= 0 and low < 0 for low, high in spans]  # hangs entirely below zero

    slot = box.w / len(names)
    size = _names_size(names, slot, widest_word)
    if not size:
        canvas.problem(f"a step name is wider than its column ({slot:.1f} in); use shorter names")
        size = _SMALLEST_NAME
    names = [_wrap(name, slot - 0.06, size) for name in names]
    name_lines = max(name.count("\n") + 1 for name in names)
    plot = Box(box.x, box.y, box.w, box.h - 0.12 - name_lines * size * 1.2 / 72)

    room = _LINE_H + 0.1
    low = min(0.0, *(low for low, _ in spans))
    high = max(0.0, *(high for _, high in spans))
    scale = _with_room(
        low, high, plot.h, room if any(sunk) else 0.0, room if not all(sunk) else 0.0
    )
    holder = (scale.high - scale.low) * 0.05

    data = CategoryChartData(number_format="General")
    data.categories = names
    data.add_series("Base", [low if low >= 0 else min(high, 0.0) for low, high in spans])
    # Blank instead of zero: LibreOffice draws a bar without height as a line.
    data.add_series(
        "Acima de zero", [max(high, 0.0) - max(low, 0.0) or None for low, high in spans]
    )
    data.add_series(
        "Abaixo de zero", [min(low, 0.0) - min(high, 0.0) or None for low, high in spans]
    )
    data.add_series(_LABELS_SERIES, [-holder if below else holder for below in sunk])
    chart = add_chart(canvas, XL_CHART_TYPE.COLUMN_STACKED, data, box, plot, alt=alt)
    prepare_bars(chart, slot=slot, thickness=min(slot * 0.68, 1.1), stacked=True)
    hide_values(chart, scale)
    style_categories(chart, size=size)
    name_categories(chart)
    base, above, below, holders = chart.plots[0].series
    for series in (base, holders):
        paint(series, None)
    for series, (index, color) in product((above, below), enumerate(colors)):
        paint_bar(series, index, color)
    values = [*changes, ends[-1]]
    labels = {
        index: Label(spec.fmt(value), "inBase", size=_LABEL_SIZE, bold=True)
        for index, value in enumerate(values)
    }
    write_labels(holders, labels, chart=box)


def _wrap(text: str, width: float, size: float) -> str:
    """Break a name between words. Left to itself, LibreOffice hyphenates it."""
    lines = [""]
    for word in text.split(" "):
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and text_width(longer, size) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return "\n".join(lines)


# --- bubble ---

# Both programs draw the largest bubble with a quarter of the plot's shorter side.
_LARGEST_RADIUS = 0.125
# Smaller bubbles, tried in turn when the names don't fit between full-size ones.
_SHRINKS = (1.0, 0.8, 0.62, 0.5)
_SCALE_SERIES = "(escala das bolhas)"
_COVERED = 0.12  # share of a name that may cover something and still read well


def draw_bubbles(canvas: Canvas, spec: BubbleChart, box: Box, alt: str) -> None:
    plot = Box(box.x + 0.5, box.y + 0.08, box.w - 0.6, box.h - 0.08 - _NAMES_H)
    layout, shrink = _arrange_bubbles(spec, plot)
    if layout.clashes:
        names = " and ".join(f'"{name}"' for name in layout.clashes[:3])
        canvas.problem(
            f"the bubbles are too close for their names, starting with {names}; "
            "show fewer points, or use bars or a table"
        )

    data = BubbleChartData(number_format="General")
    if shrink < 1:
        # Neither program shrinks bubbles on request, but both scale them by the
        # largest one, so a larger one that nobody sees does it.
        largest = max(point.size for point in spec.points) / shrink**2
        data.add_series(_SCALE_SERIES).add_data_point(spec.x_average, spec.y_average, largest)
    for point in spec.points:
        data.add_series(point.name).add_data_point(point.x, point.y, point.size)
    chart = add_chart(canvas, XL_CHART_TYPE.BUBBLE, data, box, plot, alt=alt)
    chart.plots[0].bubble_scale = 100
    # Each axis crosses the other at the average, so the axes are the reference lines.
    for axis, scale, fmt, average in (
        (chart.category_axis, layout.x, spec.x_fmt, spec.x_average),
        (chart.value_axis, layout.y, spec.y_fmt, spec.y_average),
    ):
        set_range(axis, scale)
        axis.major_unit = scale.step
        axis.crosses_at = average
        axis.has_major_gridlines = False
        axis.major_tick_mark = XL_TICK_MARK.NONE
        axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        axis.tick_labels.font.size = Pt(theme.SMALL_SIZE)
        axis.tick_labels.font.color.theme_color = SLOT[Color.MUTED]
        axis.tick_labels.number_format = axis_code(
            scale.low, scale.high, decimals=scale.decimals, suffix=fmt.suffix
        )
        axis.tick_labels.number_format_is_linked = False
        axis.format.line.color.theme_color = SLOT[Color.MUTED]
        axis.format.line.width = Pt(1)
        axis.format.line.dash_style = MSO_LINE.DASH
    for place, text in layout.averages:
        canvas.text(place, text, name="Média", size=theme.SMALL_SIZE, color=Color.MUTED)

    drawn = list(chart.plots[0].series)
    if shrink < 1:
        paint(drawn.pop(0), None)
    for point, series, spot in zip(spec.points, drawn, layout.spots, strict=True):
        color = point.color or Color.CONTEXT
        paint(series, color)
        series.invert_if_negative = False
        series.format.line.color.theme_color = SLOT[Color.WHITE]
        label = Label(
            spot.text,
            spot.place,
            bold=point.color is not None,
            color=text_on(color) if spot.place == "ctr" else Color.INK,
            down=spot.down,
            right=spot.right,
            opaque=spot.place != "ctr" and any(_overlap(spot.box, ln) for ln in layout.lines),
        )
        write_labels(series, {0: label}, chart=box)


@dataclass(frozen=True)
class _Circle:
    x: float
    y: float
    r: float

    def gap(self, box: Box) -> float:
        """Distance from the edge of the circle to ``box``; negative when they overlap."""
        across = self.x - min(max(self.x, box.x), box.right)
        down = self.y - min(max(self.y, box.y), box.bottom)
        return math.hypot(across, down) - self.r

    def under(self, box: Box) -> float:
        """Area of ``box`` over the circle; 0 when only the corners of its square touch."""
        if self.gap(box) >= 0:
            return 0.0
        return _overlap(box, Box(self.x - self.r, self.y - self.r, 2 * self.r, 2 * self.r))


@dataclass(frozen=True)
class _Spot:
    """A candidate for a label: the native position, plus a shift down and to the right."""

    text: str
    place: str
    box: Box
    down: float = 0.0
    right: float = 0.0


@dataclass(frozen=True)
class _Bubbles:
    """Where everything goes, and the names that still cover something."""

    x: Scale
    y: Scale
    averages: list[tuple[Box, str]]
    lines: list[Box]
    spots: list[_Spot]
    clashes: list[str]


def _arrange_bubbles(spec: BubbleChart, plot: Box) -> tuple[_Bubbles, float]:
    """The largest bubbles that leave room for the names, and how much they shrank."""
    layouts = []
    for sizes in (True, False):  # with the figure under each name, then without
        for shrink in _SHRINKS:
            layout = _place_bubbles(spec, plot, shrink, sizes=sizes)
            if not layout.clashes:
                return layout, shrink
            layouts.append((layout, shrink))
    return min(layouts, key=lambda item: len(item[0].clashes))


def _place_bubbles(spec: BubbleChart, plot: Box, shrink: float, *, sizes: bool) -> _Bubbles:
    points = spec.points
    unit = shrink * _LARGEST_RADIUS * min(plot.w, plot.h) / math.sqrt(max(p.size for p in points))
    radii = [unit * math.sqrt(point.size) for point in points]
    x = _bubble_scale([p.x for p in points], radii, plot.w, spec.x_average)
    y = _bubble_scale([p.y for p in points], radii, plot.h, spec.y_average)
    circles = [
        _Circle(plot.x + plot.w * x.share(p.x), plot.y + plot.h * (1 - y.share(p.y)), radius)
        for p, radius in zip(points, radii, strict=True)
    ]
    line_x = plot.x + plot.w * x.share(spec.x_average)
    line_y = plot.y + plot.h * (1 - y.share(spec.y_average))
    averages = _name_averages(spec, plot, circles, line_x, line_y)
    lines = [Box(line_x - 0.02, plot.y, 0.04, plot.h), Box(plot.x, line_y - 0.02, plot.w, 0.04)]
    texts = [f"{p.name}\n{spec.size_fmt(p.size)}" if sizes or p.color else p.name for p in points]
    spots, covered = _place_labels(texts, circles, plot, [box for box, _ in averages], lines)
    clashes = [
        point.name
        for point, spot, area in zip(points, spots, covered, strict=True)
        if area > _COVERED * spot.box.w * spot.box.h
    ]
    return _Bubbles(x, y, averages, lines, spots, clashes)


def _bubble_scale(
    values: Sequence[float], radii: Sequence[float], length: float, average: float
) -> Scale:
    """Nice limits, widened until no bubble is cut by the edge of the plot."""
    scale = nice_scale(min(*values, average), max(*values, average))
    while any(
        scale.share(value) * length < radius for value, radius in zip(values, radii, strict=True)
    ):
        scale = Scale(scale.low - scale.step, scale.high, scale.step)
    while any(
        (1 - scale.share(value)) * length < radius
        for value, radius in zip(values, radii, strict=True)
    ):
        scale = Scale(scale.low, scale.high + scale.step, scale.step)
    return scale


def _name_averages(
    spec: BubbleChart, plot: Box, circles: Sequence[_Circle], line_x: float, line_y: float
) -> list[tuple[Box, str]]:
    """Name the two reference lines, each at whichever end is freer."""
    named = []
    for average, fmt, vertical in (
        (spec.y_average, spec.y_fmt, False),
        (spec.x_average, spec.x_fmt, True),
    ):
        text = f"{spec.average_name}: {fmt(average)}"
        width = text_width(text, theme.SMALL_SIZE) + 0.05
        ends = (
            (Box(line_x + 0.07, y, width, 0.19) for y in (plot.y, plot.bottom - 0.2))
            if vertical
            else (Box(x, line_y - 0.21, width, 0.19) for x in (plot.x + 0.05, plot.right - width))
        )
        best = min(ends, key=lambda end: sum(circle.under(end) for circle in circles))
        named.append((best, text))
    return named


def _place_labels(
    texts: Sequence[str],
    circles: Sequence[_Circle],
    plot: Box,
    taken: Sequence[Box],
    lines: Sequence[Box],
) -> tuple[list[_Spot], list[float]]:
    """Find a spot for each label where it covers nothing and names the right bubble.

    The labels start together on one side. Then each one is reconsidered given
    where the others are, until nobody moves. Labels can block each other that
    way, so every side gets a try, and the best arrangement wins. Returns the
    spots, and how much of each label still covers something.
    """

    def alone(index: int, spot: _Spot) -> float:
        """What the label covers wherever the other labels are."""
        area = spot.box.w * spot.box.h
        others = [circle for i, circle in enumerate(circles) if i != index]
        nearest = min((circle.gap(spot.box) for circle in others), default=math.inf)
        return (
            area
            - _overlap(spot.box, plot)
            + sum(_overlap(spot.box, box) for box in taken)
            + sum(circle.under(spot.box) for circle in others)
            # Nearer to another bubble, it would name the wrong one: as bad as half covered.
            + (area / 2 if nearest < circles[index].gap(spot.box) else 0.0)
        )

    def untidy(spot: _Spot) -> float:
        """Being near its bubble and off the reference lines breaks the ties."""
        crossed = sum(_overlap(spot.box, line) for line in lines)
        return 2 * crossed + 0.02 * (abs(spot.down) + abs(spot.right))

    def under_others(index: int, spot: _Spot, chosen: Sequence[_Spot]) -> float:
        return sum(_overlap(spot.box, other.box) for i, other in enumerate(chosen) if i != index)

    options = [_spots(text, circle) for text, circle in zip(texts, circles, strict=True)]
    covers = [{spot: alone(i, spot) for spot in spots} for i, spots in enumerate(options)]
    costs = [{spot: area + untidy(spot) for spot, area in spots.items()} for spots in covers]

    def settle(side: str) -> tuple[float, list[_Spot]]:
        chosen = [next(spot for spot in spots if spot.place == side) for spots in options]
        for _ in range(10):
            before = list(chosen)
            for index, spots in enumerate(options):
                tried = [costs[index][s] + 1.5 * under_others(index, s, chosen) for s in spots]
                chosen[index] = spots[tried.index(min(tried))]
            if chosen == before:
                break
        total = sum(costs[i][s] + under_others(i, s, chosen) for i, s in enumerate(chosen))
        return total, chosen

    _, chosen = min((settle(side) for side in ("r", "l", "t", "b")), key=lambda tried: tried[0])
    covered = [covers[i][spot] + under_others(i, spot, chosen) for i, spot in enumerate(chosen)]
    return chosen, covered


def _spots(text: str, circle: _Circle) -> list[_Spot]:
    """Inside the bubble if it fits, then around it: sides, corners, above and below."""
    lines = text.split("\n")
    w = max(text_width(line, theme.CHART_SIZE, bold=True) for line in lines) + 0.06
    h = _LINE_H * len(lines)
    gap = circle.r + 0.05
    left, top = circle.x - w / 2, circle.y - h / 2
    spots = []
    if w <= 1.8 * circle.r and h <= 1.4 * circle.r:
        spots.append(_Spot(text, "ctr", Box(left, top, w, h)))
    beside = {"r": circle.x + gap, "l": circle.x - gap - w}
    for down in (0.0, -gap / 2, gap / 2):
        for place, x in beside.items():
            spots.append(_Spot(text, place, Box(x, top + down, w, h), down=down))
    corner = gap * math.sqrt(0.5)
    for down in (-corner - h / 2, corner + h / 2):
        for place, right in (("r", corner - gap), ("l", gap - corner)):
            box = Box(beside[place] + right, top + down, w, h)
            spots.append(_Spot(text, place, box, down=down, right=right))
    for right in (0.0, -w / 3, w / 3):
        spots.append(_Spot(text, "t", Box(left + right, circle.y - gap - h, w, h), right=right))
        spots.append(_Spot(text, "b", Box(left + right, circle.y + gap, w, h), right=right))
    return spots


def _overlap(a: Box, b: Box) -> float:
    w = min(a.right, b.right) - max(a.x, b.x)
    h = min(a.bottom, b.bottom) - max(a.y, b.y)
    return max(w, 0.0) * max(h, 0.0)
