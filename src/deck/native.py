"""Native, editable charts: what python-pptx leaves out.

The .pptx is read by PowerPoint and turned into PDF by LibreOffice, and the two
disagree wherever the file says nothing. So this module says everything: where
the plot sits, how negative bars are painted, which points have labels.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from lxml import etree
from pptx.chart.chart import Chart
from pptx.enum.chart import XL_CHART_TYPE, XL_TICK_LABEL_POSITION, XL_TICK_MARK
from pptx.oxml.ns import qn
from pptx.util import Pt

from src.deck import theme
from src.deck.canvas import Canvas
from src.deck.fmt import axis_code
from src.deck.spec import Fmt
from src.deck.template import emu
from src.deck.theme import SLOT, Box, Color, xml_slot

_C15 = "http://schemas.microsoft.com/office/drawing/2012/chart"


def add_chart(
    canvas: Canvas, kind: XL_CHART_TYPE, data: Any, box: Box, plot: Box, *, alt: str
) -> Chart:
    """Add a bare chart whose plot area is exactly ``plot``.

    Pinning the plot is what lets the engine line up text with bars and know
    beforehand whether a label fits.
    """
    frame = canvas.slide.shapes.add_chart(
        kind, emu(box.x), emu(box.y), emu(box.w), emu(box.h), data
    )
    frame.name = "Gráfico"
    frame._element.nvGraphicFramePr.cNvPr.set("descr", alt)
    chart: Chart = frame.chart
    chart.has_legend = False
    chart.has_title = False
    chart.font.size = Pt(theme.CHART_SIZE)
    chart.font.name = "+mn-lt"
    chart.font.color.theme_color = SLOT[Color.INK]
    _pin_plot(chart, box, plot)
    return chart


def _pin_plot(chart: Chart, box: Box, plot: Box) -> None:
    area = chart._chartSpace.chart.plotArea
    layout = area.find(qn("c:layout"))
    if layout is None:
        layout = etree.Element(qn("c:layout"))
        area.insert(0, layout)
    layout.clear()
    manual = etree.SubElement(layout, qn("c:manualLayout"))
    for tag, value in (
        ("layoutTarget", "inner"),
        ("xMode", "edge"),
        ("yMode", "edge"),
        ("x", (plot.x - box.x) / box.w),
        ("y", (plot.y - box.y) / box.h),
        ("w", plot.w / box.w),
        ("h", plot.h / box.h),
    ):
        text = value if isinstance(value, str) else f"{value:.5f}"
        etree.SubElement(manual, qn(f"c:{tag}")).set("val", text)


def paint(target: Any, color: Color | None) -> None:
    """Fill a series with a flat colour. ``None`` makes it invisible."""
    if color is None:
        target.format.fill.background()
    else:
        target.format.fill.solid()
        target.format.fill.fore_color.theme_color = SLOT[color]
    target.format.line.fill.background()


def paint_bar(series: Any, index: int, color: Color) -> None:
    """Fill one bar of a series with its own colour."""
    paint(series.points[index], color)
    for point in series._element.findall(qn("c:dPt")):
        position = point.find(qn("c:idx"))
        if int(position.get("val")) == index and point.find(qn("c:invertIfNegative")) is None:
            flag = etree.Element(qn("c:invertIfNegative"))
            flag.set("val", "0")
            position.addnext(flag)


def prepare_bars(chart: Chart, *, slot: float, thickness: float, stacked: bool) -> None:
    """Set the bar thickness, and paint negative bars like the others.

    Without an explicit ``invertIfNegative``, LibreOffice draws a negative bar
    upwards and PowerPoint paints it white. A bar with its own colour needs the
    flag again: see ``paint_bar``.
    """
    plot = chart.plots[0]
    plot.gap_width = min(round(100 * (slot / thickness - 1)), 500)
    if stacked:
        plot.overlap = 100
    plot.vary_by_categories = False
    for series in plot.series:
        series.invert_if_negative = False


# --- axes ---


@dataclass(frozen=True)
class Scale:
    low: float
    high: float
    step: float

    @property
    def decimals(self) -> int:
        return max(0, -math.floor(math.log10(self.step) + 1e-9))

    @property
    def ticks(self) -> list[float]:
        count = round((self.high - self.low) / self.step)
        return [self.low + index * self.step for index in range(count + 1)]

    def share(self, value: float) -> float:
        """Position of ``value`` between the two ends, from 0 to 1."""
        return (value - self.low) / (self.high - self.low)


def nice_scale(low: float, high: float, *, zero: bool = False) -> Scale:
    """Round limits with 4 to 6 ticks and some air around the data."""
    if zero or 0 <= low < 0.35 * high:
        low = min(low, 0.0)
    if zero:
        high = max(high, 0.0)
    span = (high - low) or abs(high) or 1.0
    raw = span / 4
    magnitude = 10.0 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= raw * 0.999)
    bottom = math.floor((low - (0.08 * span if low else 0)) / step) * step
    if low >= 0:
        bottom = max(bottom, 0.0)
    top = math.ceil((high + (0.10 * span if high else 0)) / step) * step
    return Scale(bottom, max(top, bottom + step), step)


def style_categories(chart: Chart, *, size: float = theme.CHART_SIZE, line: bool = True) -> None:
    axis = chart.category_axis
    axis.has_major_gridlines = False
    axis.major_tick_mark = XL_TICK_MARK.NONE
    axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    axis.tick_labels.font.size = Pt(size)
    if line:
        axis.format.line.color.theme_color = SLOT[Color.CONTEXT]
        axis.format.line.width = Pt(0.75)
    else:
        axis.format.line.fill.background()
    # Never rotate the labels; the engine makes sure they fit.
    axis._element.find(qn("c:txPr")).find(qn("a:bodyPr")).set("rot", "0")


def name_categories(chart: Chart) -> None:
    """Print every category name; left alone, PowerPoint decides which to drop."""
    axis = chart.category_axis._element
    skip = etree.Element(qn("c:tickLblSkip"))
    skip.set("val", "1")
    axis.find(qn("c:noMultiLvlLbl")).addprevious(skip)


def style_values(chart: Chart, scale: Scale, fmt: Fmt, *, gridlines: bool = True) -> None:
    """Show the value axis, as a quiet reference."""
    axis = chart.value_axis
    set_range(axis, scale)
    axis.major_unit = scale.step
    axis.major_tick_mark = axis.minor_tick_mark = XL_TICK_MARK.NONE
    axis.has_major_gridlines = gridlines
    if gridlines:
        axis.major_gridlines.format.line.color.theme_color = SLOT[Color.PANEL]
        axis.major_gridlines.format.line.width = Pt(0.75)
    labels = axis.tick_labels
    labels.font.size = Pt(theme.SMALL_SIZE)
    labels.font.color.theme_color = SLOT[Color.MUTED]
    labels.number_format = axis_code(
        scale.low, scale.high, decimals=scale.decimals, suffix=fmt.suffix
    )
    labels.number_format_is_linked = False
    axis.format.line.fill.background()


def hide_values(chart: Chart, scale: Scale) -> None:
    """Drop the value axis: every bar carries its own figure."""
    axis = chart.value_axis
    set_range(axis, scale)
    axis.has_major_gridlines = False
    axis.visible = False


def set_range(axis: Any, scale: Scale) -> None:
    axis.minimum_scale = round(scale.low, 6)
    axis.maximum_scale = round(scale.high, 6)


# --- labels ---


@dataclass(frozen=True)
class Label:
    """Text pinned to one point. ``place`` is the OOXML position, and ``down`` and
    ``right`` move the text from there, in inches. ``opaque`` hides what is behind."""

    text: str
    place: str
    size: float = theme.CHART_SIZE
    bold: bool = False
    color: Color = Color.INK
    down: float = 0.0
    right: float = 0.0
    opaque: bool = False


def write_labels(series: Any, labels: Mapping[int, Label], *, chart: Box) -> None:
    """Label the given points, and only those. ``chart`` is the frame of the chart."""
    root = etree.Element(qn("c:dLbls"))
    for index in sorted(labels):
        root.append(_label_xml(index, labels[index], chart))
    _shape_and_flags(root, show=False)
    extension = etree.SubElement(
        etree.SubElement(root, qn("c:extLst")),
        qn("c:ext"),
        {"uri": "{CE6537A1-D6FC-4f65-9D91-7224C49458BB}"},
        nsmap={"c15": _C15},
    )
    # A label moved away from its point would get a leader line in LibreOffice.
    etree.SubElement(extension, f"{{{_C15}}}showLeaderLines").set("val", "0")

    element = series._element
    for old in element.findall(qn("c:dLbls")):
        element.remove(old)
    anchor = next(
        child for child in element if child.tag in {qn("c:cat"), qn("c:val"), qn("c:xVal")}
    )
    anchor.addprevious(root)


def _label_xml(index: int, label: Label, chart: Box) -> etree._Element:
    root = etree.Element(qn("c:dLbl"))
    etree.SubElement(root, qn("c:idx")).set("val", str(index))
    if label.down or label.right:
        manual = etree.SubElement(etree.SubElement(root, qn("c:layout")), qn("c:manualLayout"))
        etree.SubElement(manual, qn("c:x")).set("val", f"{label.right / chart.w:.5f}")
        etree.SubElement(manual, qn("c:y")).set("val", f"{label.down / chart.h:.5f}")
    rich = etree.SubElement(etree.SubElement(root, qn("c:tx")), qn("c:rich"))
    frame = etree.SubElement(rich, qn("a:bodyPr"))
    frame.set("wrap", "none")
    # The margins PowerPoint gives its own labels; left out, they would be wider.
    for side, margin in (("lIns", 38100), ("tIns", 19050), ("rIns", 38100), ("bIns", 19050)):
        frame.set(side, str(margin))
    etree.SubElement(rich, qn("a:lstStyle"))
    # Lines beside a point start (or end) next to it instead of being centred.
    align = {"r": "l", "l": "r"}.get(label.place, "ctr")
    for line in label.text.split("\n"):
        paragraph = etree.SubElement(rich, qn("a:p"))
        etree.SubElement(paragraph, qn("a:pPr")).set("algn", align)
        run = etree.SubElement(paragraph, qn("a:r"))
        style = etree.SubElement(run, qn("a:rPr"))
        style.set("lang", "pt-BR")
        style.set("sz", str(round(label.size * 100)))
        style.set("b", str(int(label.bold)))
        fill = etree.SubElement(style, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:schemeClr")).set("val", xml_slot(label.color))
        etree.SubElement(run, qn("a:t")).text = line
    _shape_and_flags(root, show=True, place=label.place, opaque=label.opaque)
    return root


def _shape_and_flags(
    root: etree._Element, *, show: bool, place: str = "", opaque: bool = False
) -> None:
    shape = etree.SubElement(root, qn("c:spPr"))
    if opaque:
        fill = etree.SubElement(shape, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:schemeClr")).set("val", xml_slot(Color.WHITE))
    else:
        etree.SubElement(shape, qn("a:noFill"))
    etree.SubElement(etree.SubElement(shape, qn("a:ln")), qn("a:noFill"))
    if place:
        etree.SubElement(root, qn("c:dLblPos")).set("val", place)
    for flag in (
        "showLegendKey",
        "showVal",
        "showCatName",
        "showSerName",
        "showPercent",
        "showBubbleSize",
    ):
        on = show and flag == "showVal"
        etree.SubElement(root, qn(f"c:{flag}")).set("val", str(int(on)))


def spread(
    centers: Sequence[float], heights: Sequence[float], *, top: float, bottom: float
) -> list[float]:
    """Move stacked labels apart until none overlaps, each staying near its own centre."""
    order = sorted(range(len(centers)), key=lambda index: centers[index])
    moved = list(centers)
    for _ in range(200):
        clash = False
        for above, below in pairwise(order):
            overlap = (heights[above] + heights[below]) / 2 - (moved[below] - moved[above])
            if overlap > 1e-4:
                moved[above] -= overlap / 2
                moved[below] += overlap / 2
                clash = True
        first, last = order[0], order[-1]
        if moved[first] - heights[first] / 2 < top - 1e-4:
            moved[first] = top + heights[first] / 2
            clash = True
        if moved[last] + heights[last] / 2 > bottom + 1e-4:
            moved[last] = bottom - heights[last] / 2
            clash = True
        if not clash:
            break
    return moved
