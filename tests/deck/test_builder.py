from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn

from src.deck.blocks import heat, text_over
from src.deck.builder import build_deck
from src.deck.native import nice_scale, spread
from src.deck.spec import (
    BubbleChart,
    Column,
    Deck,
    HeatMap,
    HeatRow,
    Marimekko,
    MekkoColumn,
    PanelItem,
    Step,
    Table,
    Visual,
    Waterfall,
)
from src.deck.theme import Color
from tests.deck._sample import (
    BARS,
    BUBBLES,
    COLUMNS,
    HEATMAP,
    LINE,
    PANEL,
    STACKED_BARS,
    VISUALS,
    WATERFALL,
    content,
    sample_deck,
)


def build(tmp_path: Path, *slides: Any) -> tuple[Any, list[str]]:
    path = tmp_path / "deck.pptx"
    problems = build_deck(Deck(title="Teste", slides=slides), path)
    return Presentation(str(path)), problems


def only_chart(tmp_path: Path, visual: Visual) -> Any:
    deck, problems = build(tmp_path, content(visual))
    assert problems == []
    return next(shape.chart for shape in deck.slides[0].shapes if shape.has_chart)


def values(chart: Any) -> list[list[float | None]]:
    return [list(series.values) for series in chart.plots[0].series]


def _charts(deck: Any) -> Iterator[Any]:
    for slide in deck.slides:
        for shape in slide.shapes:
            if shape.has_chart:
                yield shape.chart


def test_the_sample_deck_needs_no_fixing(tmp_path: Path) -> None:
    spec = sample_deck()
    deck, problems = build(tmp_path, *spec.slides)
    assert problems == []
    # A figure and its unit are joined by a non-breaking space.
    titles = [slide.shapes.title.text.replace("\u00a0", " ") for slide in deck.slides]
    assert titles == [slide.title for slide in spec.slides]
    assert deck.slides[0].notes_slide.notes_text_frame.text == "Query 1: select 1"


def test_nothing_falls_off_the_slide(tmp_path: Path) -> None:
    deck, _ = build(tmp_path, *sample_deck().slides)
    for slide in deck.slides:
        for shape in slide.shapes:
            assert min(shape.left, shape.top, shape.width, shape.height) >= 0, shape.name
            assert shape.left + shape.width <= deck.slide_width, shape.name
            assert shape.top + shape.height <= deck.slide_height, shape.name


def test_charts_keep_the_data_so_they_can_be_edited(tmp_path: Path) -> None:
    for spec in (LINE, COLUMNS, BARS):
        chart = only_chart(tmp_path, spec)
        assert values(chart) == [list(series.values) for series in spec.series]
        assert list(chart.plots[0].categories) == list(spec.categories)
    stacked = only_chart(tmp_path, STACKED_BARS)
    assert values(stacked)[:2] == [[692, 877, 429], [493, 141, 589]]


def test_a_waterfall_can_cross_zero(tmp_path: Path) -> None:
    base, above, below, _ = values(only_chart(tmp_path, WATERFALL))
    # Danos, Pessoas, VGBL (from +12.7 down to -0.7) and the total.
    assert base == pytest.approx([0, 7.5, 0, 0])
    assert above == pytest.approx([7.5, 5.2, 12.7, 0])
    assert below == pytest.approx([0, 0, -0.7, -0.7])


def test_what_the_two_programs_would_draw_differently_is_explicit(tmp_path: Path) -> None:
    deck, _ = build(tmp_path, *sample_deck().slides)
    charts = list(_charts(deck))
    assert len(charts) == 8
    for chart in charts:
        root = chart._chartSpace
        bars = [*root.iter(qn("c:barChart"))]
        for bar in [*(s for b in bars for s in b.iter(qn("c:ser"))), *root.iter(qn("c:dPt"))]:
            if bar.getparent().getparent().tag == qn("c:lineChart"):
                continue
            # Without it, LibreOffice draws negative bars upwards.
            assert bar.find(qn("c:invertIfNegative")).get("val") == "0"
        for label in root.iter(qn("c:dLbl")):
            # A dynamic label would take the decimal separator from the reader's Windows.
            assert label.find(qn("c:tx")) is not None


def test_labels_are_written_in_portuguese(tmp_path: Path) -> None:
    def labels(visual: Visual) -> list[str]:
        root = only_chart(tmp_path, visual)._chartSpace
        return [
            "\n".join("".join(t.text for t in p.iter(qn("a:t"))) for p in label.iter(qn("a:p")))
            for label in root.iter(qn("c:dLbl"))
        ]

    assert labels(BARS) == ["+1.185", "+1.018", "+240", "−310"]
    assert labels(WATERFALL) == ["+7,5", "+5,2", "−13,4", "−0,7"]
    assert "49,1%\nenchentes" in labels(LINE)
    assert "Rural\nR$ 11,8 bi" in labels(BUBBLES)


LONG = "palavra " * 60


@pytest.mark.parametrize(
    ("expected", "slide"),
    [
        ("the title takes", content(LINE, title=LONG)),
        (
            "the side panel is too long",
            content(
                LINE,
                panel=PANEL.model_copy(update={"items": (PanelItem(heading="a", text=LONG * 3),)}),
            ),
        ),
        (
            "the table is too long",
            content(
                Table(
                    columns=(Column(title="a"), Column(title="b")),
                    rows=((LONG, LONG),) * 6,
                )
            ),
        ),
        (
            '"Responsabilidades" is wider than its table column',
            content(
                Table(
                    columns=(Column(title="a", width=20), Column(title="b", width=1)),
                    rows=(("x", "Responsabilidades"),),
                )
            ),
        ),
        (
            "a step name is wider",
            content(
                Waterfall(
                    steps=tuple(Step(name=f"Responsabilidades{i}", value=i + 1) for i in range(10))
                ),
                panel=PANEL,
            ),
        ),
        (
            'column "Habitacional" is too narrow',
            content(
                Marimekko(
                    columns=(
                        MekkoColumn(name="Habitacional", total=1),
                        MekkoColumn(name="Automóvel", total=99),
                    )
                )
            ),
        ),
        (
            "too many columns",
            content(
                HeatMap(
                    columns=tuple(f"dezembro/{i}" for i in range(16)),
                    rows=tuple(
                        HeatRow(name=name, values=(1,) * 16, reference=1) for name in ("a", "b")
                    ),
                )
            ),
        ),
    ],
)
def test_what_does_not_fit_is_reported(tmp_path: Path, expected: str, slide: Any) -> None:
    deck, problems = build(tmp_path, slide)
    assert len(problems) == 1, problems
    assert problems[0].startswith("slide 1: ")
    assert expected in problems[0]
    assert len(deck.slides) == 1  # reported, but the deck still comes out


@pytest.mark.parametrize("name", VISUALS)
def test_a_flat_or_empty_looking_series_does_not_break(tmp_path: Path, name: str) -> None:
    """Zero everywhere is a real answer from a query, and used to divide by zero."""
    visual = VISUALS[name]
    raw = visual.model_dump()
    if "series" in raw:
        for series in raw["series"]:
            series["values"] = [0.0] * len(series["values"])
    elif isinstance(visual, BubbleChart):
        for point in raw["points"]:
            point.update(x=0.0, y=0.0)
        raw.update(x_average=0.0, y_average=0.0)
    elif isinstance(visual, Waterfall):
        for step in raw["steps"]:
            step["value"] = 0.0
    build(tmp_path, content(type(visual).model_validate(raw)))


def test_heat_goes_both_ways_and_ignores_small_differences() -> None:
    assert heat(0, HEATMAP) == heat(2, HEATMAP) == heat(None, HEATMAP)
    worse, better = heat(40, HEATMAP), heat(-40, HEATMAP)
    assert int(worse[:2], 16) > int(worse[4:], 16)  # red
    assert int(better[:2], 16) < int(better[4:], 16)  # blue
    lower_is_worse = HEATMAP.model_copy(update={"higher_is_worse": False})
    assert heat(40, lower_is_worse) == better
    assert text_over("FFFFFF") is Color.INK
    assert text_over("000000") is Color.WHITE


def test_nice_scale_leaves_air_and_never_collapses() -> None:
    scale = nice_scale(41.4, 55.8)
    assert (scale.low, scale.high, scale.step) == (40, 60, 5)
    flat = nice_scale(0, 0)
    assert flat.high > flat.low


def test_stacked_labels_move_apart_inside_the_plot() -> None:
    centers = spread([1.0, 1.05, 1.1], [0.2, 0.2, 0.2], top=0.95, bottom=3.0)
    assert centers[1] - centers[0] >= 0.199
    assert centers[2] - centers[1] >= 0.199
    assert centers[0] >= 1.049
