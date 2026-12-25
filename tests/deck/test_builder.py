from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pptx.enum.chart import XL_TICK_LABEL_POSITION
from pptx.enum.dml import MSO_FILL
from pptx.oxml.ns import qn

from src.deck.blocks import heat, text_over
from src.deck.builder import build_deck
from src.deck.metrics import Run, text_height
from src.deck.native import nice_scale, spread
from src.deck.spec import (
    Bubble,
    BubbleChart,
    Callout,
    Cell,
    Column,
    ColumnChart,
    Deck,
    Fmt,
    HeatMap,
    HeatRow,
    LineChart,
    Marimekko,
    MekkoColumn,
    MekkoPart,
    PanelItem,
    Series,
    Step,
    Table,
    Visual,
    Waterfall,
)
from src.deck.theme import SLOT, SMALL_SIZE, Color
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

MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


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


def only_table(deck: Any) -> Any:
    return next(shape.table for shape in deck.slides[0].shapes if shape.has_table)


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
    assert above == [7.5, 5.2, pytest.approx(12.7), None]
    assert below == [None, None, pytest.approx(-0.7), pytest.approx(-0.7)]


def test_three_years_of_months_are_named_from_the_last_one_back(tmp_path: Path) -> None:
    months = tuple(f"{month}/{year}" for year in (24, 25, 26) for month in MONTHS)
    loss = Series(name="Danos", values=tuple(float(40 + i % 9) for i in range(36)))
    chart = only_chart(tmp_path, LineChart(categories=months, series=(loss,)))
    drawn, holder = chart.plots[0].series
    assert list(drawn.values) == list(loss.values)
    # LibreOffice would squeeze every name of the axis into its slot, in pieces.
    assert chart.category_axis.tick_label_position == XL_TICK_LABEL_POSITION.NONE
    names = [t.text for t in holder._element.iter(qn("a:t"))]
    assert names == list(months[1::2])


def test_a_marimekko_name_that_does_not_fit_joins_the_rest(tmp_path: Path) -> None:
    parts = (
        MekkoPart(name="Itaú", value=2.4),
        MekkoPart(name="Companhia Brasileira de Prestamistas", value=2.0),
        MekkoPart(name="Cardif", value=1.6),
    )
    narrow = MekkoColumn(name="Prestamista", total=10, parts=parts)
    deck, problems = build(
        tmp_path, content(Marimekko(columns=(MekkoColumn(name="Automóvel", total=90), narrow)))
    )
    assert problems == []
    drawn = [shape.name for shape in deck.slides[0].shapes if shape.name.startswith("Prest")]
    assert drawn == ["Prestamista: Itaú 24%", "Prestamista: Demais 76%"]


def test_a_marimekko_label_stays_inside_its_band(tmp_path: Path) -> None:
    columns = tuple(
        MekkoColumn(name=f"Ramo {n}", total=100, parts=(MekkoPart(name="Icatu", value=share),))
        for n, share in enumerate((6, 6.3, 6.6, 7))
    )
    deck, problems = build(tmp_path, content(Marimekko(columns=columns)))
    assert problems == []
    labels = [shape for shape in deck.slides[0].shapes if shape.name == "Rótulo"]
    leaders = [shape for shape in labels if "Icatu" in shape.text_frame.text]
    assert len(leaders) == 4
    for shape in leaders:
        size = shape.text_frame.paragraphs[0].runs[0].font.size.pt
        line = text_height([[Run("Icatu")]], 9, size)
        assert line <= shape.height.inches + (0.03 if size == SMALL_SIZE else 0)


def test_a_text_column_keeps_off_the_figures_at_its_left(tmp_path: Path) -> None:
    columns = (Column(title="Grupo"), Column(title="Var.", numeric=True), Column(title="Linha"))
    table = Table(columns=columns, rows=(("Porto", "+1,7", "Automóvel"),))
    deck, _ = build(tmp_path, content(table))
    margins = [cell.margin_left.inches for cell in only_table(deck).rows[1].cells]
    assert margins == pytest.approx([0, 0.06, 0.22], abs=0.001)


def test_the_rows_get_tighter_before_a_table_is_too_long(tmp_path: Path) -> None:
    # "Crescimento" has just enough room at the size of a header, one point smaller.
    columns = (Column(title="Linha", width=7.25), Column(title="Crescimento", numeric=True))
    table = Table(columns=columns, rows=(("Automóvel", "+5,2%"),) * 16)
    deck, problems = build(tmp_path, content(table, panel=PANEL))
    assert problems == []
    header, *rows = only_table(deck).rows
    assert {cell.text_frame.paragraphs[0].runs[0].font.size.pt for cell in header.cells} == {10}
    assert {row.cells[0].text_frame.paragraphs[0].runs[0].font.size.pt for row in rows} == {11}


def test_the_text_of_a_filled_cell_can_be_read(tmp_path: Path) -> None:
    columns = (Column(title="Linha"), Column(title="Sinistralidade", numeric=True))
    table = Table(columns=columns, rows=(("Crédito", Cell(text="203,0%", fill=Color.ALERT)),))
    deck, _ = build(tmp_path, content(table))
    cell = only_table(deck).cell(1, 1)
    assert cell.fill.fore_color.theme_color == SLOT[Color.ALERT]
    font = cell.text_frame.paragraphs[0].runs[0].font
    assert font.color.theme_color == SLOT[Color.WHITE]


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
            "36 columns leave no room for their names",
            content(
                ColumnChart(
                    categories=tuple(f"{month}/{year}" for year in (4, 5, 6) for month in MONTHS),
                    series=(Series(name="Prêmio", values=(1.0,) * 36),),
                ),
                panel=PANEL,
            ),
        ),
        (
            'no room in column "Vida" for the name Mongeral Aegon Previdência',
            content(
                Marimekko(
                    columns=(
                        MekkoColumn(
                            name="Vida",
                            total=5,
                            parts=(MekkoPart(name="Mongeral Aegon Previdência", value=3),),
                        ),
                        MekkoColumn(name="Automóvel", total=95),
                    )
                )
            ),
        ),
        (
            "the bubbles are too close for their names, starting with",
            content(
                BubbleChart(
                    points=tuple(Bubble(name=f"Grupo {n}", x=5, y=5, size=5) for n in range(15)),
                    x_average=5,
                    y_average=5,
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


# The nine largest groups of the first real deck, where two names covered other bubbles.
CROWD = {
    "Porto": (0.8, 0.8, 5.5),
    "HDI/Yelum": (6.4, 4.3, 3.6),
    "Tokio Marine": (4.6, 4.4, 3.5),
    "Allianz": (14.4, 3.0, 3.1),
    "Bradesco": (2.6, 2.7, 2.6),
    "Mapfre": (2.7, 5.5, 2.4),
    "Brasilseg": (4.2, 2.7, 2.2),
    "Caixa": (1.9, 1.8, 1.6),
    "Zurich": (1.1, -3.5, 1.5),
}


def test_crowded_bubbles_shrink_until_their_names_fit(tmp_path: Path) -> None:
    points = tuple(Bubble(name=n, x=x, y=y, size=size) for n, (x, y, size) in CROWD.items())
    crowd = BubbleChart(points=points, x_average=8.3, y_average=2.6)
    deck, problems = build(tmp_path, content(crowd, panel=PANEL))
    assert problems == []
    scale, *groups = next(_charts(deck)).plots[0].series
    assert [series.name for series in groups] == list(CROWD)
    # Both programs scale the bubbles by the largest one, which nobody sees.
    assert scale.name == "(escala das bolhas)"
    assert scale.format.fill.type == MSO_FILL.BACKGROUND
    assert _size(scale) > max(_size(series) for series in groups)


def _size(series: Any) -> float:
    return float(series._element.find(f".//{qn('c:bubbleSize')}//{qn('c:v')}").text)


def test_shares_of_a_whole_have_no_totals(tmp_path: Path) -> None:
    def labelled(*series: Series) -> int:
        chart = only_chart(
            tmp_path, ColumnChart(categories=("a", "b"), series=series, fmt=Fmt(suffix="%"))
        )
        return len(chart.plots[0].series[-1]._element.findall(f".//{qn('c:dLbl')}"))

    commission = Series(name="Comissão", values=(40.5, 45.7))
    assert labelled(commission, Series(name="Resto", values=(59.5, 54.3))) == 0
    assert labelled(commission, Series(name="Sinistro", values=(18.6, 19.8))) == 2


@pytest.mark.parametrize(
    ("name", "place"),
    [
        ("peak", "t"),
        ("trough", "b"),
        ("before the jump", "b"),  # above it, the line would run through the text
    ],
)
def test_a_comment_goes_where_the_line_does_not_cross_it(
    tmp_path: Path, name: str, place: str
) -> None:
    levels = {
        "peak": (45, 44, 45, 56, 48, 43, 42),
        "trough": (56, 52, 48, 40, 47, 53, 55),
        "before the jump": (9, 7, 7, 8.3, 15.5, 16.4, 20),
    }
    chart = only_chart(
        tmp_path,
        LineChart(
            categories=("a", "b", "c", "d", "e", "f", "g"),
            series=(Series(name="Danos", values=levels[name]),),
            callouts=(Callout(series="Danos", category="d", text="comentário longo"),),
        ),
    )
    label = chart.plots[0].series[0]._element.find(f".//{qn('c:dLbl')}")
    assert label.find(qn("c:idx")).get("val") == "3"
    assert label.find(qn("c:dLblPos")).get("val") == place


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
