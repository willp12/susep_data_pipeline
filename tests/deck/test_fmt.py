from __future__ import annotations

import pytest

from src.deck.fmt import NBSP, axis_code, keep_together, number


@pytest.mark.parametrize(
    ("value", "decimals", "signed", "expected"),
    [
        (1234.5, 1, False, "1.234,5"),
        (1234567, 0, False, "1.234.567"),
        (-13.42, 1, False, "−13,4"),
        (5.31, 1, True, "+5,3"),
        (0, 1, True, "0,0"),
        # A tiny negative rounds to zero, not to "−0,0".
        (-0.04, 1, True, "0,0"),
        # Halves go away from zero, as in a spreadsheet; Python alone gives 2 and 0,12.
        (2.5, 0, False, "3"),
        (0.125, 2, False, "0,13"),
    ],
)
def test_number(value: float, decimals: int, signed: bool, expected: str) -> None:
    assert number(value, decimals, signed=signed) == expected


def test_figures_stay_with_their_units() -> None:
    text = keep_together("Subiu R$ 369 mi em 12 meses; fonte: queries 3, 4, 6")
    assert text == (
        f"Subiu R${NBSP}369{NBSP}mi em 12{NBSP}meses; fonte: queries{NBSP}3,{NBSP}4,{NBSP}6"
    )
    assert keep_together("3º mês em alerta") == f"3º{NBSP}mês em alerta"


def test_a_word_that_starts_like_a_unit_is_left_alone() -> None:
    assert keep_together("os 12 milagres") == "os 12 milagres"


def test_axis_code() -> None:
    assert axis_code(0, 60, suffix="%") == '0"%";−0"%"'
    # The thousands dot is a literal, so it doesn't depend on the reader's locale.
    assert axis_code(0, 1500) == '[>=1000]0"."000;0'
    # With negative ticks the minus sign has priority over the dot.
    assert axis_code(-2000, 2000) == "0;−0"
    assert axis_code(0, 1, decimals=1) == "0.0;−0.0"
