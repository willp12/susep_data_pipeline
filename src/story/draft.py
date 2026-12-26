"""What the agent submits: messages, plus where in its queries each number lives.

These mirror ``src.deck.spec``, with columns and references in the place of
values. ``describe`` prints them as TypeScript, and that text is how the tool
explains its input, so the instructions can't drift from the validation.
"""

from __future__ import annotations

import json
from types import NoneType, UnionType
from typing import Annotated, Any, Literal, Self, Union, get_args, get_origin

from annotated_types import Ge, Le, MaxLen, MinLen
from pydantic import BaseModel, Field, model_validator

from src.deck.spec import Model, Panel
from src.story.claims import Check
from src.story.retractions import Retraction

Tone = Literal["primary", "alert", "context", "light", "deep", "amber"]
DateName = Literal["mes", "tri"]


class _FromQuery(Model):
    query: int = Field(description="query_no whose rows are drawn, in the order they came")


class SeriesDraft(Model):
    column: str
    name: str = Field(description="as printed in the chart")
    color: Tone | None = Field(
        default=None, description='leave out, or "alert" for the series the title talks about'
    )


class CalloutDraft(Model):
    series: str
    at: str = Field(description='category as printed, e.g. "2T24"')
    text: str = Field(default="", description="2 to 4 words, printed under the value")


class SideDraft(Model):
    title: str = Field(description="1 or 2 short words")
    column: str
    format: str


class _Categories(_FromQuery):
    names: str = Field(description="column with the categories: a date, or a name")
    names_format: DateName | None = Field(
        default=None, description='how to print dates: "mes" = out/26 (default), "tri" = 3T26'
    )
    series: tuple[SeriesDraft, ...] = Field(min_length=1, max_length=5)
    format: str


class LineDraft(_Categories):
    """Evolution over time, up to 3 lines."""

    kind: Literal["line"]
    callouts: tuple[CalloutDraft, ...] = Field(default=(), max_length=4)
    zero_based: bool = False


class ColumnDraft(_Categories):
    """Vertical bars over time. More than one series = stacked."""

    kind: Literal["column"]
    highlight: tuple[str, ...] = Field(default=(), description="categories as printed")


class BarDraft(_Categories):
    """Ranking, up to 15 bars. More than one series = stacked."""

    kind: Literal["bar"]
    highlight: tuple[str, ...] = Field(default=(), description="categories as printed")
    side: SideDraft | None = Field(default=None, description="figures to the right of the bars")


class WaterfallDraft(_FromQuery):
    """How the parts add up to a change. The code draws the total."""

    kind: Literal["waterfall"]
    names: str
    value: str
    format: str = Field(description='signed, e.g. "+bi1" or "+pp1"')
    total: str = "Total"


class MarimekkoDraft(_FromQuery):
    """Who leads in markets of different sizes. One row per market and player,
    with every player: the code adds the markets up and folds the small ones.
    Takes the whole page: no panel, and the reading goes in `text`."""

    kind: Literal["marimekko"]
    names: str = Field(description="column with the market")
    parts: str = Field(description="column with the player")
    value: str
    format: str
    highlight: tuple[str, ...] = Field(default=(), description="markets, not players")
    max_columns: int = Field(default=7, ge=3, le=9)
    max_parts: int = Field(default=3, ge=1, le=3)
    min_share: float = Field(default=0.06, gt=0, lt=1, description="smallest share worth a name")
    others: str = Field(default="Outras linhas", description="name of the folded markets")


class HeatMapDraft(_FromQuery):
    """Several rows over time, coloured by the distance from each row's usual level.
    One query row per name and date."""

    kind: Literal["heatmap"]
    names: str = Field(description="column with the row's name")
    over: str = Field(description="column with the period")
    over_format: DateName | None = None
    value: str
    format: str = "pct0"
    reference: str | None = Field(
        default=None,
        description="column with the usual level; default: median of all periods but the last",
    )
    reference_title: str = "Mediana"
    side: tuple[SideDraft, ...] = Field(default=(), max_length=2)
    higher_is_worse: bool = True


class BubbleDraft(_FromQuery):
    """Two rates and a size for 2 to 15 names, with the market average as cross-hairs."""

    kind: Literal["bubble"]
    names: str
    x: str
    y: str
    size: str
    x_format: str = "+pct0"
    y_format: str = "pct0"
    size_format: str = "bi1"
    x_average: str = Field(description='reference to the market\'s x, e.g. "q5.crescimento"')
    y_average: str = Field(description="reference to the market's y")
    average_name: str = "Mercado"
    highlight: tuple[str, ...] = ()


class TableColumnDraft(Model):
    title: str
    column: str
    format: str | None = Field(default=None, description="leave out for text")
    width: float | None = Field(default=None, gt=0, description="relative; a figure takes 1")


class TableDraft(_FromQuery):
    """A small table of figures, up to 16 rows."""

    kind: Literal["table"]
    columns: tuple[TableColumnDraft, ...] = Field(min_length=2, max_length=9)


class WordsDraft(Model):
    """A table of sentences, such as triggers to watch. Cells take {references}."""

    kind: Literal["words"]
    columns: tuple[str, ...] = Field(min_length=2, max_length=5, description="headers")
    widths: tuple[float, ...] = Field(default=(), description="relative, one per column")
    rows: tuple[tuple[str, ...], ...] = Field(min_length=1, max_length=8)


ChartDraft = Annotated[
    LineDraft
    | ColumnDraft
    | BarDraft
    | WaterfallDraft
    | MarimekkoDraft
    | HeatMapDraft
    | BubbleDraft
    | TableDraft
    | WordsDraft,
    Field(discriminator="kind"),
]


class ExhibitDraft(Model):
    title: str = Field(description="what the chart shows; the reading goes in the slide title")
    unit: str = Field(default="", description='e.g. "R$ bilhões, 12 meses até out/26"')
    chart: ChartDraft
    text: tuple[str, ...] = Field(
        default=(), max_length=3, description="sentences under the chart, if there is no panel"
    )


class SlideDraft(Model):
    section: str = Field(description='shared by neighbouring slides, e.g. "Sinistralidade"')
    title: str = Field(description="the message in one sentence with a verb, up to 2 lines")
    exhibits: tuple[ExhibitDraft, ...] = Field(min_length=1, max_length=2)
    panel: Panel | None = Field(
        default=None, description="the reading beside the chart; only with a single exhibit"
    )
    split: float = Field(default=0.5, ge=0.3, le=0.7, description="width of the first of two")
    note: str = Field(default="", description="definition or caveat, printed before the source")
    checks: tuple[Check, ...] = Field(min_length=1, max_length=8)
    corrects: tuple[Retraction, ...] = Field(
        default=(), max_length=2, description="only if it proves an earlier edition wrong"
    )

    @model_validator(mode="after")
    def _marimekko_alone(self) -> Self:
        crowded = self.panel or len(self.exhibits) > 1
        if crowded and any(isinstance(e.chart, MarimekkoDraft) for e in self.exhibits):
            raise ValueError(
                "a marimekko takes the whole page: leave out the panel and any other exhibit, "
                "and write the reading in the exhibit's `text`"
            )
        return self


class BlockDraft(Model):
    number: str = Field(description='a single figure, e.g. "{q3[last].bruta:pct1}"')
    heading: str = Field(description="what the figure is and why it matters, in one sentence")
    text: str = Field(description="the cause or the consequence, in one or two sentences")
    # The other tones are too light for text on white.
    color: Literal["primary", "alert", "deep"] = "primary"


class CoverDraft(_FromQuery):
    """The indicator drawn as bars on the cover, the last one in colour."""

    column: str
    caption: str = Field(description='e.g. "sinistralidade de Danos por trimestre, 1T22 a 3T26"')


class ClosingDraft(Model):
    """The executive summary. It also goes out alone, as the e-mail that many readers stop at,
    so it has to make sense without the slides."""

    title: str = Field(
        description="the message of the whole deck, up to 2 lines; also the subject of the "
        "e-mail, so what matters comes first"
    )
    blocks: tuple[BlockDraft, ...] = Field(
        min_length=3, max_length=3, description="the most important first"
    )
    note: str = ""
    checks: tuple[Check, ...] = Field(min_length=1, max_length=8)
    cover: CoverDraft
    questions: tuple[str, ...] = Field(
        min_length=2, max_length=5, description="what this edition leaves open, for the next ones"
    )


# --- the models as TypeScript ---

_PRIMITIVES = {str: "string", int: "number", float: "number", bool: "boolean"}


def describe(model: type[BaseModel]) -> str:
    """The model and the ones inside it, each as a TypeScript type."""
    pending, seen = [model], {model}
    blocks = []
    while pending:
        current = pending.pop(0)
        lines = []
        for name, field in sorted(current.model_fields.items(), key=lambda f: f[0] != "kind"):
            optional = "" if field.is_required() else "?"
            comment = "; ".join(filter(None, (_limits(field.metadata), field.description)))
            line = f"  {name}{optional}: {_type_name(field.annotation, pending, seen)}"
            lines.append(f"{line}; // {comment}" if comment else f"{line};")
        # Only our own docstrings: a model without one inherits BaseModel's.
        doc = " ".join((current.__dict__.get("__doc__") or "").split())
        header = [f"// {doc}"] if doc else []
        blocks.append("\n".join([*header, f"type {_title(current)} = {{", *lines, "}"]))
    return "\n".join(blocks)


def _title(model: type[BaseModel]) -> str:
    return model.__name__.removesuffix("Draft")


def _type_name(annotation: Any, pending: list[Any], seen: set[Any]) -> str:
    if annotation in _PRIMITIVES:
        return _PRIMITIVES[annotation]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation not in seen:
            seen.add(annotation)
            pending.append(annotation)
        return _title(annotation)
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return _type_name(args[0], pending, seen)
    if origin is Literal:
        return " | ".join(json.dumps(value, ensure_ascii=False) for value in args)
    if origin in (Union, UnionType):
        return " | ".join(_type_name(arg, pending, seen) for arg in args if arg is not NoneType)
    if origin is tuple:
        inner = _type_name(args[0], pending, seen)
        return f"({inner})[]" if " | " in inner else f"{inner}[]"
    raise TypeError(f"no TypeScript for {annotation!r}")


def _limits(metadata: list[Any]) -> str:
    low = next((m.min_length for m in metadata if isinstance(m, MinLen)), None)
    high = next((m.max_length for m in metadata if isinstance(m, MaxLen)), None)
    if high is not None and low == high:
        return f"exactly {high}"
    if high is not None:
        return f"{low} to {high}" if low else f"up to {high}"
    floor = next((m.ge for m in metadata if isinstance(m, Ge)), None)
    ceiling = next((m.le for m in metadata if isinstance(m, Le)), None)
    return f"{floor} to {ceiling}" if ceiling is not None else ""
