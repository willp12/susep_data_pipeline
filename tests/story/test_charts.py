from typing import Any

import pytest
from pydantic import TypeAdapter

from src.deck.spec import (
    BarChart,
    BubbleChart,
    ColumnChart,
    HeatMap,
    LineChart,
    Marimekko,
    Table,
    Visual,
    Waterfall,
)
from src.deck.theme import Color
from src.story.charts import resolve_chart
from src.story.draft import ChartDraft
from src.story.results import Reader, Result, StoryError
from tests.story._data import RESULTS

_DRAFT: TypeAdapter[Any] = TypeAdapter(ChartDraft)


def _resolve(
    draft: dict[str, Any], unit: str = "R$ bilhões", extra: Result | None = None
) -> Visual:
    results = {**RESULTS, **({extra.number: extra} if extra else {})}
    return resolve_chart(_DRAFT.validate_python(draft), unit, Reader(results), "exhibit 1")


_BARS = {
    "kind": "bar",
    "query": 3,
    "names": "linha",
    "series": [{"column": "premio", "name": "Prêmio"}],
    "format": "bi1",
}


def test_line_reads_dates_and_values_in_order() -> None:
    chart = _resolve(
        {
            "kind": "line",
            "query": 2,
            "names": "tri",
            "names_format": "tri",
            "series": [{"column": "bruta", "name": "Bruta"}],
            "format": "pct1",
        },
        "% do prêmio ganho",
    )
    assert isinstance(chart, LineChart)
    assert chart.categories == ("4T25", "1T26", "2T26", "3T26")
    assert chart.series[0].values == pytest.approx((44.9, 46.1, 45.8, 51.5))
    assert chart.fmt(51.5) == "51,5%"


def test_bars_highlight_and_print_a_side_column() -> None:
    side = {"title": "Var.", "column": "cresc", "format": "+pct1"}
    chart = _resolve({**_BARS, "highlight": ["VGBL"], "side": side})
    assert isinstance(chart, BarChart)
    assert chart.highlight == ("VGBL",)
    assert chart.side is not None
    assert chart.side.values == ("+8,8%", "+8,2%", "−8,4%")


def test_columns_stack_their_series() -> None:
    series = [{"column": "premio", "name": "Prêmio"}, {"column": "var", "name": "Variação"}]
    chart = _resolve({**_BARS, "kind": "column", "series": series})
    assert isinstance(chart, ColumnChart)
    assert [item.name for item in chart.series] == ["Prêmio", "Variação"]


def test_waterfall_leaves_the_total_to_the_code() -> None:
    draft = {"kind": "waterfall", "query": 3, "names": "linha", "value": "var", "format": "+bi1"}
    chart = _resolve(draft)
    assert isinstance(chart, Waterfall)
    assert [step.value for step in chart.steps] == pytest.approx([5.2, 6.1, -12.4])


def test_marimekko_adds_up_the_markets_and_folds_the_small_ones() -> None:
    draft = {"kind": "marimekko", "query": 4, "names": "linha", "parts": "marca"}
    chart = _resolve({**draft, "value": "premio", "format": "bi1", "max_columns": 3})
    assert isinstance(chart, Marimekko)
    assert [column.name for column in chart.columns] == ["Automóvel", "Vida", "Outras linhas"]
    assert [column.total for column in chart.columns] == pytest.approx([35.0, 35.0, 6.7])
    # "Outros" is part of the total, not a leader.
    assert [part.name for part in chart.columns[1].parts] == ["Bradesco", "Prudential"]


def test_marimekko_folds_what_is_too_narrow_for_a_name() -> None:
    draft = {"kind": "marimekko", "query": 4, "names": "linha", "parts": "marca"}
    chart = _resolve({**draft, "value": "premio", "format": "bi1", "others": "Demais"})
    assert isinstance(chart, Marimekko)
    # Aeronáutico alone would be too narrow, so the smallest of the others joins it.
    assert [column.name for column in chart.columns] == ["Automóvel", "Vida", "Demais"]


def test_heatmap_compares_each_row_with_its_own_median() -> None:
    rows = [
        {"linha": linha, "mes": f"2026-{month:02d}-01", "sin": value}
        for linha, values in {"Auto": (0.6, 0.5, 0.7, 0.9), "Vida": (0.2, 0.3, 0.2, 0.2)}.items()
        for month, value in enumerate(values, start=7)
    ]
    query = Result(6, "", "", rows)
    draft = {"kind": "heatmap", "query": 6, "names": "linha", "over": "mes", "value": "sin"}
    chart = _resolve(draft, "% do prêmio ganho", query)
    assert isinstance(chart, HeatMap)
    assert chart.columns == ("jul/26", "ago/26", "set/26", "out/26")
    assert [row.reference for row in chart.rows] == pytest.approx([60.0, 20.0])
    assert chart.full_color_at == 30.0


def test_heatmap_refuses_two_rows_for_the_same_cell() -> None:
    query = Result(6, "", "", [{"linha": "Auto", "mes": "2026-07-01", "sin": 0.5}] * 2)
    draft = {"kind": "heatmap", "query": 6, "names": "linha", "over": "mes", "value": "sin"}
    with pytest.raises(StoryError, match="one row per name and period"):
        _resolve(draft, "%", query)


def test_bubbles_take_the_average_from_a_cell() -> None:
    draft = {"kind": "bubble", "query": 3, "names": "linha", "x": "cresc", "y": "sin"}
    averages = {"x_average": "q1.alta", "y_average": "q2[last].bruta"}
    chart = _resolve({**draft, **averages, "size": "premio", "highlight": ["VGBL"]})
    assert isinstance(chart, BubbleChart)
    assert (chart.x_average, chart.y_average) == pytest.approx((4.1, 51.5))
    assert [point.color for point in chart.points] == [None, None, Color.ALERT]


def test_table_aligns_figures_and_keeps_text() -> None:
    columns = [
        {"title": "Linha", "column": "linha"},
        {"title": "Prêmio, R$ bilhões", "column": "premio", "format": "bi1"},
        {"title": "Variação", "column": "cresc", "format": "+pct1"},
    ]
    table = _resolve({"kind": "table", "query": 3, "columns": columns}, "R$ bilhões e %")
    assert isinstance(table, Table)
    assert [column.numeric for column in table.columns] == [False, True, True]
    assert table.rows[2] == ("VGBL", "135,3", "−8,4%")


def test_words_fill_their_cells() -> None:
    draft = {
        "kind": "words",
        "columns": ["Indicador", "Hoje", "Gatilho"],
        "widths": [2, 1, 2],
        "rows": [["Sinistralidade", "{q2[last].bruta:pct1}", "acima de {=50%}"]],
    }
    table = _resolve(draft, "")
    assert isinstance(table, Table)
    assert table.rows == (("Sinistralidade", "51,5%", "acima de 50%"),)


@pytest.mark.parametrize(
    ("changes", "unit", "complaint"),
    [
        ({"query": 5}, "R$ bilhões", "q5 returned no rows"),
        ({"query": 8}, "R$ bilhões", "there is no q8"),
        ({"names": "ramo"}, "R$ bilhões", "q3 has no column ramo"),
        ({}, "12 meses até out/26", 'so say "R$ bilhões" there'),
        ({"highlight": ["Auto"]}, "R$ bilhões", 'highlight "Auto" isn\'t in the chart'),
        ({"series": [{"column": "linha", "name": "x"}]}, "R$ bilhões", "not a number"),
        ({"format": "rs"}, "R$ bilhões", "doesn't work in a chart"),
    ],
)
def test_a_chart_that_would_not_read_is_refused(
    changes: dict[str, Any], unit: str, complaint: str
) -> None:
    with pytest.raises(StoryError) as error:
        _resolve({**_BARS, **changes}, unit)
    assert complaint in str(error.value)


def test_a_long_ranking_is_refused() -> None:
    query = Result(6, "", "", [{"linha": f"L{n}", "premio": 1e9 * n} for n in range(1, 20)])
    with pytest.raises(StoryError, match="19 bars are too many"):
        _resolve({**_BARS, "query": 6}, "R$ bilhões", query)


def test_a_callout_has_to_point_to_a_category() -> None:
    draft = {
        "kind": "line",
        "query": 2,
        "names": "tri",
        "names_format": "tri",
        "series": [{"column": "bruta", "name": "Bruta"}],
        "format": "pct1",
        "callouts": [{"series": "Bruta", "at": "jul/26"}],
    }
    with pytest.raises(StoryError, match='callout at "jul/26" isn\'t in the chart, which has 4T25'):
        _resolve(draft, "%")
