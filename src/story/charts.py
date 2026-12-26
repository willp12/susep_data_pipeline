"""Turns a chart draft into the engine's spec, with the values of its query."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from itertools import takewhile
from statistics import median
from typing import Any

from src.deck.blocks import column_width
from src.deck.spec import (
    BarChart,
    Bubble,
    BubbleChart,
    Callout,
    Column,
    ColumnChart,
    Fmt,
    HeatMap,
    HeatRow,
    LineChart,
    Marimekko,
    MekkoColumn,
    MekkoPart,
    Series,
    SideColumn,
    Step,
    Table,
    Visual,
    Waterfall,
)
from src.deck.theme import BODY, Color
from src.story.draft import (
    BarDraft,
    BubbleDraft,
    ChartDraft,
    ColumnDraft,
    HeatMapDraft,
    LineDraft,
    MarimekkoDraft,
    TableDraft,
    WaterfallDraft,
    WordsDraft,
)
from src.story.formats import Style, number_style, scaled, write_value
from src.story.results import Reader, Result, StoryError, as_date
from src.story.text import fill

_MOST_BARS = 15
_REST = {"demais", "outros", "outras", "outros grupos", "outras linhas"}

# What the subtitle has to say when the figures are printed without their unit.
_UNIT_WORDS = {"bi": r"bi\b|bilh", "mi": r"mi\b|milh", "pct": r"%", "pp": r"ponto|p\.p\."}


def resolve_chart(draft: ChartDraft, unit: str, reader: Reader, where: str) -> Visual:
    """The chart with its numbers. Raises ``StoryError`` on what the author has to fix."""
    if isinstance(draft, WordsDraft):
        return _words(draft, reader, where)
    rows = _Rows(reader.result(draft.query))
    match draft:
        case LineDraft():
            return _line(draft, rows, unit)
        case ColumnDraft():
            return _columns(draft, rows, unit)
        case BarDraft():
            return _bars(draft, rows, unit)
        case WaterfallDraft():
            return _waterfall(draft, rows, unit)
        case MarimekkoDraft():
            return _marimekko(draft, rows, reader)
        case HeatMapDraft():
            return _heatmap(draft, rows, unit)
        case BubbleDraft():
            return _bubbles(draft, rows, reader)
        case TableDraft():
            return _table(draft, rows, unit)


class _Rows:
    """The rows of one query, read column by column."""

    def __init__(self, result: Result) -> None:
        self._result = result
        if not result.rows:
            raise StoryError(f"q{result.number} returned no rows")

    def __len__(self) -> int:
        return len(self._result.rows)

    def where(self, column: str) -> str:
        return f"q{self._result.number}.{column}"

    def names(self, column: str, code: str | None = None) -> tuple[str, ...]:
        """Labels as the chart prints them: dates by month, the rest as it is."""
        return tuple(self._name(value, column, code) for value in self._result.column(column))

    def _name(self, value: Any, column: str, code: str | None) -> str:
        if code or as_date(value) or value is None:
            return write_value(value, code, self.where(column))
        return str(value).strip()

    def raw(self, column: str) -> list[Any]:
        return self._result.column(column)

    def numbers(self, column: str, style: Style) -> tuple[float, ...]:
        where = self.where(column)
        return tuple(scaled(value, style, where) for value in self._result.column(column))

    def series(self, column: str, style: Style) -> tuple[float | None, ...]:
        """The same, but a NULL is a gap in the line."""
        where = self.where(column)
        values = self._result.column(column)
        return tuple(None if v is None else scaled(v, style, where) for v in values)

    def written(self, column: str, code: str | None) -> tuple[str, ...]:
        """Figures as text, for table cells and side columns; the unit is in the header."""
        if code is None:
            return self.names(column)
        where = self.where(column)
        values = self._result.column(column)
        if re.search(r"mes|tri|txt|rs", code):
            return tuple("–" if v is None else write_value(v, code, where) for v in values)
        style = number_style(code)
        fmt = style.fmt(bare=True)
        return tuple("–" if v is None else fmt(scaled(v, style, where)) for v in values)


def _known(wanted: Iterable[str], names: Sequence[str], what: str) -> None:
    for name in wanted:
        if name not in names:
            raise StoryError(f'{what} "{name}" isn\'t in the chart, which has {", ".join(names)}')


def _says_unit(style: Style, text: str, where: str) -> None:
    words = _UNIT_WORDS.get(style.unit)
    if words and not re.search(words, text, re.IGNORECASE):
        name = {"bi": "R$ bilhões", "mi": "R$ milhões", "pct": "%", "pp": "pontos"}[style.unit]
        raise StoryError(f'{where} prints the figures without a unit, so say "{name}" there')


# --- one value per category and series ---


def _categorical(
    draft: LineDraft | ColumnDraft | BarDraft, rows: _Rows, unit: str
) -> dict[str, Any]:
    style = number_style(draft.format)
    _says_unit(style, unit, "the unit line of this chart")
    return {
        "categories": rows.names(draft.names, draft.names_format),
        "series": tuple(
            Series(
                name=item.name,
                values=rows.series(item.column, style),
                color=Color(item.color) if item.color else None,
            )
            for item in draft.series
        ),
        "fmt": style.fmt(bare=True),
    }


def _line(draft: LineDraft, rows: _Rows, unit: str) -> LineChart:
    parts = _categorical(draft, rows, unit)
    _known((item.at for item in draft.callouts), parts["categories"], "callout at")
    _known((item.series for item in draft.callouts), [s.name for s in draft.series], "series")
    callouts = tuple(
        Callout(series=item.series, category=item.at, text=item.text) for item in draft.callouts
    )
    return LineChart(**parts, callouts=callouts, zero_based=draft.zero_based)


def _columns(draft: ColumnDraft, rows: _Rows, unit: str) -> ColumnChart:
    parts = _categorical(draft, rows, unit)
    _known(draft.highlight, parts["categories"], "highlight")
    return ColumnChart(**parts, highlight=draft.highlight)


def _bars(draft: BarDraft, rows: _Rows, unit: str) -> BarChart:
    if len(rows) > _MOST_BARS:
        raise StoryError(
            f"{len(rows)} bars are too many; keep the {_MOST_BARS} that matter with a LIMIT"
        )
    parts = _categorical(draft, rows, unit)
    _known(draft.highlight, parts["categories"], "highlight")
    side = None
    if draft.side:
        values = rows.written(draft.side.column, draft.side.format)
        side = SideColumn(title=draft.side.title, values=values)
    return BarChart(**parts, highlight=draft.highlight, side=side)


# --- the other forms ---


def _waterfall(draft: WaterfallDraft, rows: _Rows, unit: str) -> Waterfall:
    style = number_style(draft.format)
    _says_unit(style, unit, "the unit line of this chart")
    names, values = rows.names(draft.names), rows.numbers(draft.value, style)
    return Waterfall(
        steps=tuple(Step(name=n, value=v) for n, v in zip(names, values, strict=True)),
        total=draft.total,
        fmt=style.fmt(bare=True),
    )


def _marimekko(draft: MarimekkoDraft, rows: _Rows, reader: Reader) -> Marimekko:
    style = number_style(draft.format)
    markets: dict[str, dict[str, float]] = {}
    for market, player, value in zip(
        rows.names(draft.names),
        rows.names(draft.parts),
        rows.numbers(draft.value, style),
        strict=True,
    ):
        shares = markets.setdefault(market, {})
        shares[player] = shares.get(player, 0.0) + value
    totals = {name: sum(shares.values()) for name, shares in markets.items()}
    kept, folded = _split_markets(totals, draft)
    _known(draft.highlight, kept, "highlight")
    columns = [
        MekkoColumn(
            name=name,
            total=totals[name],
            parts=_leaders(markets[name], totals[name], draft),
            highlight=name in draft.highlight,
        )
        for name in kept
    ]
    if folded:
        columns.append(MekkoColumn(name=draft.others, total=sum(totals[n] for n in folded)))
        reader.remarks.append(f"{draft.others}: {_listed(folded)}")
    return Marimekko(columns=tuple(columns), fmt=style.fmt(bare=False))


def _split_markets(
    totals: Mapping[str, float], draft: MarimekkoDraft
) -> tuple[list[str], list[str]]:
    """The markets that get a column, largest first, and the ones too small for a name."""
    ranked = sorted((name for name in totals if totals[name] > 0), key=lambda n: -totals[n])
    whole = sum(totals[name] for name in ranked)

    def fits(name: str, value: float) -> bool:
        return value / whole * BODY.w >= column_width(name)

    kept = list(takewhile(lambda name: fits(name, totals[name]), ranked))[: draft.max_columns]
    folded = ranked[len(kept) :]
    # The folded column needs a place and a name too.
    while folded and kept:
        if len(kept) < draft.max_columns and fits(draft.others, sum(totals[n] for n in folded)):
            break
        folded.insert(0, kept.pop())
    if not kept:
        raise StoryError("no market is wide enough for its name; shorten the names or use a bar")
    return kept, folded


def _listed(names: Sequence[str], most: int = 5) -> str:
    shown = [*names[:most], f"mais {len(names) - most}"] if len(names) > most else list(names)
    return " e ".join(filter(None, (", ".join(shown[:-1]), shown[-1])))


def _leaders(
    shares: Mapping[str, float], total: float, draft: MarimekkoDraft
) -> tuple[MekkoPart, ...]:
    named = [(name, value) for name, value in shares.items() if name.casefold() not in _REST]
    largest = sorted(named, key=lambda item: item[1], reverse=True)[: draft.max_parts]
    return tuple(
        MekkoPart(name=name, value=value)
        for name, value in largest
        if value >= draft.min_share * total
    )


def _heatmap(draft: HeatMapDraft, rows: _Rows, unit: str) -> HeatMap:
    style = number_style(draft.format)
    _says_unit(style, unit, "the unit line of this chart")
    names, periods = rows.names(draft.names), rows.names(draft.over, draft.over_format)
    values = rows.series(draft.value, style)
    cells = dict(zip(zip(names, periods, strict=True), values, strict=True))
    if len(cells) < len(names):
        raise StoryError("the heat map needs one row per name and period; this query repeats some")
    columns = _in_order(periods, rows.raw(draft.over))
    references = (
        dict(zip(names, rows.series(draft.reference, style), strict=True))
        if (draft.reference)
        else {}
    )
    sides = [
        dict(zip(names, rows.written(side.column, side.format), strict=True)) for side in draft.side
    ]
    lines = []
    for name in dict.fromkeys(names):
        line = tuple(cells.get((name, column)) for column in columns)
        usual = references.get(name) if draft.reference else _median(line[:-1])
        if usual is None:
            raise StoryError(f'"{name}" has no usual level to compare with')
        extra = tuple(side[name] for side in sides)
        lines.append(HeatRow(name=name, values=line, reference=usual, extra=extra))
    percent = style.unit in ("pct", "pp")
    return HeatMap(
        columns=columns,
        rows=tuple(lines),
        reference=draft.reference_title,
        extra=tuple(side.title for side in draft.side),
        full_color_at=_strongest(lines, percent=percent),
        higher_is_worse=draft.higher_is_worse,
        scale_unit="pontos" if percent else {"bi": "bi", "mi": "mi"}.get(style.unit, ""),
        fmt=Fmt(decimals=style.decimals, signed=style.sign == "+"),
    )


def _in_order(periods: Sequence[str], values: Sequence[Any]) -> tuple[str, ...]:
    """Dates sort themselves; any other name of a period keeps the query's order."""
    dates = {period: as_date(value) for period, value in zip(periods, values, strict=True)}
    if all(dates.values()):
        return tuple(sorted(dates, key=lambda period: str(dates[period])))
    return tuple(dates)


def _median(values: Sequence[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return median(known) if known else None


def _strongest(rows: Sequence[HeatRow], *, percent: bool) -> float:
    """Distance that gets the full colour: the largest one, or 30 points for a ratio.

    Without the ceiling, one wild cell would wash out everything else.
    """
    gaps = [abs(v - row.reference) for row in rows for v in row.values if v is not None]
    largest = max(gaps, default=0.0) or 1.0
    if percent:
        return next((step for step in (5.0, 10.0, 15.0, 20.0) if largest <= step), 30.0)
    return largest


def _bubbles(draft: BubbleDraft, rows: _Rows, reader: Reader) -> BubbleChart:
    x, y, size = (number_style(c) for c in (draft.x_format, draft.y_format, draft.size_format))
    names = rows.names(draft.names)
    _known(draft.highlight, names, "highlight")
    points = zip(
        names,
        rows.numbers(draft.x, x),
        rows.numbers(draft.y, y),
        rows.numbers(draft.size, size),
        strict=True,
    )
    return BubbleChart(
        points=tuple(
            Bubble(
                name=name,
                x=across,
                y=up,
                size=weight,
                color=Color.ALERT if name in draft.highlight else None,
            )
            for name, across, up, weight in points
        ),
        x_fmt=x.fmt(bare=True),
        y_fmt=y.fmt(bare=True),
        size_fmt=size.fmt(bare=False),
        x_average=scaled(reader.value(draft.x_average), x, draft.x_average),
        y_average=scaled(reader.value(draft.y_average), y, draft.y_average),
        average_name=draft.average_name,
    )


def _table(draft: TableDraft, rows: _Rows, unit: str) -> Table:
    columns, cells = [], []
    for item in draft.columns:
        if item.format and not re.search(r"mes|tri|txt|rs", item.format):
            _says_unit(number_style(item.format), f"{unit} {item.title}", f'column "{item.title}"')
        numeric = bool(item.format) and item.format != "txt"
        width = item.width or (1.0 if numeric else 2.4)
        columns.append(Column(title=item.title, width=width, numeric=numeric))
        cells.append(rows.written(item.column, item.format))
    return Table(columns=tuple(columns), rows=tuple(zip(*cells, strict=True)))


def _words(draft: WordsDraft, reader: Reader, where: str) -> Table:
    widths = draft.widths or (1.0,) * len(draft.columns)
    if len(widths) != len(draft.columns):
        raise StoryError(f"{len(widths)} widths for {len(draft.columns)} columns")
    return Table(
        columns=tuple(
            Column(title=title, width=width)
            for title, width in zip(draft.columns, widths, strict=True)
        ),
        rows=tuple(
            tuple(fill(cell, reader, f"{where}, row {number}") for cell in row)
            for number, row in enumerate(draft.rows, start=1)
        ),
    )
