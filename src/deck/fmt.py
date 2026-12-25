"""Brazilian number formatting, the same in the text and in the chart labels.

Chart labels are written as text, already formatted. A native label would take
the decimal separator from the reader's Windows settings and show "51.5" next
to a title that says "51,5".
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

MINUS = "\u2212"
NBSP = "\u00a0"
_UNITS = r"mi|bi|tri|mil|milhões|bilhões|pontos?|p\.p\.|meses|mês|anos?|trimestres?"


def number(value: float, decimals: int = 0, *, signed: bool = False) -> str:
    """Format 1234.5 as "1.234,5", with a real minus sign.

    Halves round away from zero, as in Excel, so a figure in the text never
    differs from the same figure in a spreadsheet.
    """
    exact = Decimal(repr(float(value)))
    rounded = exact.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    digits = f"{abs(rounded):,.{decimals}f}".translate(str.maketrans(",.", ".,"))
    if rounded < 0:
        return MINUS + digits
    return ("+" if signed and rounded > 0 else "") + digits


def axis_code(low: float, high: float, *, decimals: int = 0, suffix: str = "") -> str:
    """Number format for the ticks from ``low`` to ``high``.

    Ticks are the only numbers a chart still formats itself. The dot in the
    thousands is a literal between digits, so it reads "1.500" in any locale. A
    format has room for either that or the minus sign, and negative ticks come
    first: LibreOffice drops their sign unless it's spelled out.
    """
    unit = f'"{suffix}"' if suffix else ""
    digits = f"0.{'0' * decimals}" if decimals else "0"
    if low >= 0 and high >= 1000 and not decimals:
        return f'[>=1000]0"."000{unit};0{unit}'
    return f"{digits}{unit};{MINUS}{digits}{unit}"


def keep_together(text: str) -> str:
    """Bind figures to their units, so a line never breaks between them."""
    text = re.sub(rf"R\$ (?=[\d{MINUS}])", f"R${NBSP}", text)
    text = re.sub(r"\bquer(y|ies) \d+(, \d+)*", lambda m: m[0].replace(" ", NBSP), text)
    return re.sub(rf"(?:(?<=\d)|(?<=\dº)) (?=(?:{_UNITS})(?!\w))", NBSP, text)
