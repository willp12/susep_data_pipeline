from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from src.deck.spec import (
    BarChart,
    Callout,
    Column,
    ContentSlide,
    Deck,
    Fmt,
    HeatMap,
    HeatRow,
    LineChart,
    Series,
    SideColumn,
    Table,
)
from tests.deck._sample import LINE, PANEL, TABLE, content, sample_deck

AB = ("a", "b")


@pytest.mark.parametrize(
    ("message", "build"),
    [
        (
            "has 1 values for 2 categories",
            lambda: LineChart(categories=AB, series=(Series(name="s", values=(1,)),)),
        ),
        (
            "repeated category: a",
            lambda: LineChart(categories=("a", "a"), series=(Series(name="s", values=(1, 2)),)),
        ),
        (
            "finite number",
            lambda: LineChart(categories=AB, series=(Series(name="s", values=(1, math.nan)),)),
        ),
        (
            "has no values",
            lambda: LineChart(categories=AB, series=(Series(name="s", values=(None, None)),)),
        ),
        (
            "isn't in the chart",
            lambda: LineChart(
                categories=AB,
                series=(Series(name="s", values=(1, 2)),),
                callouts=(Callout(series="s", category="c"),),
            ),
        ),
        (
            "one value per category",
            lambda: BarChart(
                categories=AB,
                series=(Series(name="s", values=(1, 2)),),
                side=SideColumn(title="%", values=("1",)),
            ),
        ),
        (
            "doesn't match the columns",
            lambda: HeatMap(
                columns=AB,
                rows=(
                    HeatRow(name="r", values=(1, 2), reference=0),
                    HeatRow(name="s", values=(1,), reference=0),
                ),
            ),
        ),
        (
            "1 cells for 2 columns",
            lambda: Table(columns=(Column(title="a"), Column(title="b")), rows=(("x",),)),
        ),
    ],
)
def test_data_that_does_not_match_is_refused(message: str, build: object) -> None:
    with pytest.raises(ValidationError, match=message):
        build()  # type: ignore[operator]


def test_two_exhibits_leave_no_room_for_a_panel() -> None:
    with pytest.raises(ValidationError, match="not both"):
        content(LINE, TABLE, panel=PANEL)


def test_the_sign_comes_before_the_currency() -> None:
    fmt = Fmt(decimals=1, prefix="R$ ", suffix=" bi", signed=True)
    assert [fmt(-13.4), fmt(12.7), fmt(0)] == ["−R$ 13,4 bi", "+R$ 12,7 bi", "R$ 0,0 bi"]


def test_a_deck_survives_the_trip_to_json() -> None:
    deck = sample_deck()
    assert Deck.model_validate_json(deck.model_dump_json()) == deck


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        ContentSlide.model_validate(content(LINE).model_dump() | {"position": 3})
