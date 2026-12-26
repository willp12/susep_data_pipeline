"""How the story prints values: ``bi1`` is "R$ 149,4 bi", ``pct1`` is "51,5%".

Values come from the marts in their own units (reais, and ratios as fractions),
and the scale is applied here. A misplaced factor of a thousand is one of the
easiest mistakes to publish, so nobody converts by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Literal

from src.deck.spec import Fmt
from src.story.results import StoryError, as_date, month_name, quarter_name

HELP = (
    "bi, mi, rs (reais; rs picks mi or bi), pct (fraction as %), pp (difference of fractions, "
    "in points), x (times), n (number), mes, tri, txt. A digit sets the decimals (pct1), "
    '"+" shows the sign (+pct1) and "abs " drops it (abs pct1)'
)

_CODE = re.compile(r"(?P<sign>\+|abs )?(?P<unit>bi|mi|rs|pct|pp|x|n|mes|tri|txt)(?P<decimals>\d)?")
_FACTOR = {"bi": 1e-9, "mi": 1e-6, "mil": 1e-3, "pct": 100.0, "pp": 100.0, "x": 1.0, "n": 1.0}
_MONEY = ("bi", "mi", "mil")


@dataclass(frozen=True)
class Style:
    unit: str
    decimals: int = 0
    sign: Literal["", "+", "abs"] = ""

    @property
    def factor(self) -> float:
        return _FACTOR[self.unit]

    def fmt(self, *, bare: bool) -> Fmt:
        """Number format for already scaled values.

        ``bare`` is for charts and tables, where the subtitle or the header
        already says "R$ bilhões" and only % and x stay beside the figure.
        """
        money = self.unit in _MONEY and not bare
        suffix = {"pct": "%", "x": "x"}.get(self.unit, "")
        return Fmt(
            decimals=self.decimals,
            prefix="R$ " if money else "",
            suffix=f" {self.unit}" if money else suffix,
            signed=self.sign == "+",
        )


def parse_style(code: str) -> Style:
    match = _CODE.fullmatch(code.strip())
    if not match or int(match["decimals"] or 0) > 3:
        raise StoryError(f'unknown format "{code}"; use {HELP}')
    sign = (match["sign"] or "").strip()
    return Style(match["unit"], int(match["decimals"] or 0), sign)  # type: ignore[arg-type]


def number_style(code: str) -> Style:
    """The same, for charts: every mark needs one scale, so no rs, dates or text."""
    style = parse_style(code)
    if style.unit not in _FACTOR:
        raise StoryError(f'format "{code}" doesn\'t work in a chart; use bi, mi, pct, pp, x or n')
    return style


def scaled(value: Any, style: Style, where: str) -> float:
    """A number in the unit it will be printed in."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise StoryError(f"{where} is {value!r}, not a number")
    if style.unit in ("pct", "pp") and abs(value) > 10:
        raise StoryError(
            f"{where} is {value:g}, which would print as {value * 100:,.0f}%; "
            "pct and pp take fractions (0.515 for 51.5%)"
        )
    amount = float(value) * style.factor
    return abs(amount) if style.sign == "abs" else amount


def write_value(value: Any, code: str | None, where: str) -> str:
    """Print one value inside a sentence, with its unit."""
    if value is None:
        raise StoryError(f"{where} is NULL")
    if isinstance(value, list | dict):
        raise StoryError(f"{where} is an array or a struct; bring its values as rows and columns")
    if code is None:
        return _write_plain(value, where)
    style = parse_style(code)
    if style.unit in ("mes", "tri"):
        day = as_date(value)
        if day is None:
            raise StoryError(f"{where} is {value!r}, not a date")
        return month_name(day) if style.unit == "mes" else quarter_name(day)
    if style.unit == "txt":
        return str(value)
    if style.unit == "rs":
        style = _pick_money(value, style)
    amount = scaled(value, style, where)
    text = style.fmt(bare=False)(amount)
    if amount and style.unit in _MONEY and not re.search(r"[1-9]", text):
        raise StoryError(f"{where} would print as {text}; use mi or rs")
    if style.unit == "pp":
        text += " ponto" if abs(round(amount, style.decimals)) < 2 else " pontos"
    return text


def _write_plain(value: Any, where: str) -> str:
    if isinstance(value, bool):
        raise StoryError(f"{where} is true/false; use it in a check, not in the text")
    if day := as_date(value):
        return month_name(day)
    if isinstance(value, float) and not value.is_integer():
        raise StoryError(f"say how to print {where} ({value:g}): {HELP}")
    return Style("n").fmt(bare=False)(value) if isinstance(value, int | float) else str(value)


def _pick_money(value: Any, style: Style) -> Style:
    size = abs(value) if isinstance(value, int | float) else 0
    if size >= 999.5e6:
        return replace(style, unit="bi", decimals=1)
    if size >= 999.5e3:
        return replace(style, unit="mi", decimals=1 if size < 10e6 else 0)
    return replace(style, unit="mil", decimals=0)
