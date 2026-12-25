"""What a deck says: slides, exhibits and charts, with every number resolved.

This is the contract between whoever writes the story and the engine that draws
it. It holds values and messages, never positions: layout is the engine's job.
Text accepts ``**bold**``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.deck.fmt import MINUS, number
from src.deck.theme import Color


class Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Fmt(Model):
    """How to print a value: ``Fmt(decimals=1, suffix="%")(51.5)`` is "51,5%".

    The sign comes before the currency: "−R$ 13,4 bi".
    """

    decimals: int = Field(default=0, ge=0, le=3)
    prefix: str = ""
    suffix: str = ""
    signed: bool = False

    def __call__(self, value: float) -> str:
        figure = number(value, self.decimals, signed=self.signed)
        digits = figure.lstrip(f"+{MINUS}")
        sign = figure.removesuffix(digits)
        return f"{sign}{self.prefix}{digits}{self.suffix}"


def _refuse_repeats(what: str, names: Iterable[str]) -> None:
    """A repeated name usually means a query that returned more rows than expected."""
    repeated = [name for name, count in Counter(names).items() if count > 1]
    if repeated:
        raise ValueError(f"repeated {what}: {', '.join(repeated)}")


class Series(Model):
    name: str
    values: tuple[float | None, ...]
    color: Color | None = None


class _Categorical(Model):
    """Charts with one value per category and series."""

    categories: tuple[str, ...] = Field(min_length=2)
    series: tuple[Series, ...] = Field(min_length=1, max_length=5)
    fmt: Fmt = Fmt()

    @model_validator(mode="after")
    def _same_length(self) -> Self:
        _refuse_repeats("category", self.categories)
        _refuse_repeats("series", (series.name for series in self.series))
        for series in self.series:
            if len(series.values) != len(self.categories):
                raise ValueError(
                    f"series {series.name!r} has {len(series.values)} values"
                    f" for {len(self.categories)} categories"
                )
            if all(value is None for value in series.values):
                raise ValueError(f"series {series.name!r} has no values")
        return self


class Callout(Model):
    """A comment on one point of a line, printed with the point's value."""

    series: str
    category: str
    text: str = ""


class LineChart(_Categorical):
    kind: Literal["line"] = "line"
    callouts: tuple[Callout, ...] = ()
    zero_based: bool = False

    @model_validator(mode="after")
    def _callouts_exist(self) -> Self:
        names = {series.name for series in self.series}
        for callout in self.callouts:
            if callout.series not in names or callout.category not in self.categories:
                raise ValueError(f"callout on a point that isn't in the chart: {callout}")
        return self


class ColumnChart(_Categorical):
    """Vertical bars, for values over time. More than one series means stacked."""

    kind: Literal["column"] = "column"
    highlight: tuple[str, ...] = ()


class SideColumn(Model):
    """A column of figures printed to the right of the bars, one per category."""

    title: str
    values: tuple[str, ...]


class BarChart(_Categorical):
    """Horizontal bars, for rankings. More than one series means stacked."""

    kind: Literal["bar"] = "bar"
    highlight: tuple[str, ...] = ()
    side: SideColumn | None = None

    @model_validator(mode="after")
    def _side_matches(self) -> Self:
        if self.side and len(self.side.values) != len(self.categories):
            raise ValueError("the side column needs one value per category")
        return self


class Step(Model):
    name: str
    value: float
    color: Color | None = None


class Waterfall(Model):
    """How each part adds up to a total change."""

    kind: Literal["waterfall"] = "waterfall"
    steps: tuple[Step, ...] = Field(min_length=2, max_length=10)
    total: str = "Total"
    fmt: Fmt = Fmt(decimals=1, signed=True)

    @model_validator(mode="after")
    def _distinct_steps(self) -> Self:
        _refuse_repeats("step", (step.name for step in self.steps))
        return self


class MekkoPart(Model):
    name: str
    value: float = Field(gt=0)


class MekkoColumn(Model):
    name: str
    total: float = Field(gt=0)
    parts: tuple[MekkoPart, ...] = ()
    highlight: bool = False


class Marimekko(Model):
    """Share of each part (height) in markets of different sizes (width)."""

    kind: Literal["marimekko"] = "marimekko"
    columns: tuple[MekkoColumn, ...] = Field(min_length=2, max_length=9)
    fmt: Fmt = Fmt(decimals=1, prefix="R$ ", suffix=" bi")
    rest: str = "Demais"

    @model_validator(mode="after")
    def _distinct_columns(self) -> Self:
        _refuse_repeats("column", (column.name for column in self.columns))
        return self


class HeatRow(Model):
    name: str
    values: tuple[float | None, ...]
    reference: float
    extra: tuple[str, ...] = ()


class HeatMap(Model):
    """Values over time, coloured by the distance from each row's own reference."""

    kind: Literal["heatmap"] = "heatmap"
    columns: tuple[str, ...] = Field(min_length=2, max_length=16)
    rows: tuple[HeatRow, ...] = Field(min_length=2, max_length=12)
    reference: str = "Mediana"
    extra: tuple[str, ...] = ()
    full_color_at: float = Field(default=30.0, gt=0)
    higher_is_worse: bool = True
    scale_unit: str = "pontos"
    fmt: Fmt = Fmt()

    @model_validator(mode="after")
    def _rows_match(self) -> Self:
        _refuse_repeats("column", self.columns)
        _refuse_repeats("row", (row.name for row in self.rows))
        for row in self.rows:
            if len(row.values) != len(self.columns) or len(row.extra) != len(self.extra):
                raise ValueError(f"row {row.name!r} doesn't match the columns")
        return self


class Bubble(Model):
    name: str
    x: float
    y: float
    size: float = Field(gt=0)
    color: Color | None = None


class BubbleChart(Model):
    kind: Literal["bubble"] = "bubble"
    points: tuple[Bubble, ...] = Field(min_length=2, max_length=15)
    x_fmt: Fmt = Fmt(suffix="%", signed=True)
    y_fmt: Fmt = Fmt(suffix="%")
    size_fmt: Fmt = Fmt(decimals=1, prefix="R$ ", suffix=" bi")
    x_average: float
    y_average: float
    average_name: str = "Média"

    @model_validator(mode="after")
    def _distinct_points(self) -> Self:
        _refuse_repeats("point", (point.name for point in self.points))
        return self


class Column(Model):
    title: str
    width: float = Field(default=1.0, gt=0)
    numeric: bool = False


class Cell(Model):
    text: str
    color: Color | None = None
    fill: Color | None = None


class Table(Model):
    kind: Literal["table"] = "table"
    columns: tuple[Column, ...] = Field(min_length=2, max_length=9)
    rows: tuple[tuple[Cell | str, ...], ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _rows_match(self) -> Self:
        for row in self.rows:
            if len(row) != len(self.columns):
                raise ValueError(f"a row has {len(row)} cells for {len(self.columns)} columns")
        return self


Visual = Annotated[
    LineChart | ColumnChart | BarChart | Waterfall | Marimekko | HeatMap | BubbleChart | Table,
    Field(discriminator="kind"),
]


class Exhibit(Model):
    """A chart or table with its heading, and optionally a comment under it."""

    title: str
    unit: str = ""
    visual: Visual
    text: tuple[str, ...] = ()


class PanelItem(Model):
    heading: str
    text: str


class Panel(Model):
    """The "so what" beside an exhibit."""

    title: str
    items: tuple[PanelItem, ...] = Field(min_length=1, max_length=5)


class CoverSlide(Model):
    """Title page. ``bars`` draws one indicator over time, the last one in colour."""

    kind: Literal["cover"] = "cover"
    title: str
    subtitle: str
    bars: tuple[float, ...] = ()
    caption: str = ""
    notes: str = ""


class _BodySlide(Model):
    tracker: str
    title: str
    source: str
    notes: str = ""


class Block(Model):
    number: str
    heading: str
    text: str
    color: Color = Color.PRIMARY


class SummarySlide(_BodySlide):
    """Big figures, each with its message."""

    kind: Literal["summary"] = "summary"
    blocks: tuple[Block, ...] = Field(min_length=2, max_length=4)


class ContentSlide(_BodySlide):
    """One message, proved by one or two exhibits."""

    kind: Literal["content"] = "content"
    exhibits: tuple[Exhibit, ...] = Field(min_length=1, max_length=2)
    panel: Panel | None = None
    # Share of the width that goes to the first of two exhibits.
    split: float = Field(default=0.5, ge=0.3, le=0.7)

    @model_validator(mode="after")
    def _one_or_the_other(self) -> Self:
        if self.panel and len(self.exhibits) > 1:
            raise ValueError("a slide takes two exhibits or a panel, not both")
        return self


Slide = Annotated[CoverSlide | SummarySlide | ContentSlide, Field(discriminator="kind")]


class Deck(Model):
    title: str
    slides: tuple[Slide, ...] = Field(min_length=1)
