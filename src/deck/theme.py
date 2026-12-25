"""Look of the report: palette, fonts and slide geometry.

Colours go into the file as theme slots, not hex values, so whoever opens the
.pptx can restyle the whole deck by changing its theme. Lengths are in inches,
on a 16:9 slide.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pptx.enum.dml import MSO_THEME_COLOR

THEME_NAME = "SUSEP Report"
TITLE_FONT = "Georgia"
BODY_FONT = "Arial"


class Color(StrEnum):
    """Colour by role. PRIMARY and ALERT carry the message; the rest is context."""

    INK = "ink"
    WHITE = "white"
    TITLE = "title"
    PANEL = "panel"
    PRIMARY = "primary"
    ALERT = "alert"
    CONTEXT = "context"
    AMBER = "amber"
    DEEP = "deep"
    LIGHT = "light"
    MUTED = "muted"


SLOT = {
    Color.INK: MSO_THEME_COLOR.TEXT_1,
    Color.WHITE: MSO_THEME_COLOR.BACKGROUND_1,
    Color.TITLE: MSO_THEME_COLOR.TEXT_2,
    Color.PANEL: MSO_THEME_COLOR.BACKGROUND_2,
    Color.PRIMARY: MSO_THEME_COLOR.ACCENT_1,
    Color.ALERT: MSO_THEME_COLOR.ACCENT_2,
    Color.CONTEXT: MSO_THEME_COLOR.ACCENT_3,
    Color.AMBER: MSO_THEME_COLOR.ACCENT_4,
    Color.DEEP: MSO_THEME_COLOR.ACCENT_5,
    Color.LIGHT: MSO_THEME_COLOR.ACCENT_6,
    Color.MUTED: MSO_THEME_COLOR.FOLLOWED_HYPERLINK,
}

# Hex of each theme slot, in the order OOXML wants them.
PALETTE = {
    "dk1": "1F2933",
    "lt1": "FFFFFF",
    "dk2": "0B2A3C",
    "lt2": "EEF3F6",
    "accent1": "007A99",
    "accent2": "D9481C",
    "accent3": "9FB3BF",
    "accent4": "E0A100",
    "accent5": "00546C",
    "accent6": "8CBDCC",
    "hlink": "007A99",
    "folHlink": "5B6B77",
}

# Colour of the nth series when the slide doesn't choose one. Neighbours differ
# in lightness, so they stay apart in print and for colour-blind readers.
SERIES_ORDER = (Color.PRIMARY, Color.LIGHT, Color.DEEP, Color.CONTEXT, Color.AMBER)

_DARK = {Color.PRIMARY, Color.ALERT, Color.DEEP, Color.TITLE, Color.INK, Color.MUTED}


def xml_slot(color: Color) -> str:
    """Name of the theme slot in raw OOXML, e.g. ``accent1``."""
    return str(SLOT[color].xml_value)


def web(color: Color) -> str:
    """A colour in the original palette, for HTML, e.g. ``#007A99``."""
    slot = {"tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2"}.get(xml_slot(color))
    return f"#{PALETTE[slot or xml_slot(color)]}"


def rgb(color: Color) -> tuple[float, float, float]:
    """Red, green and blue of a colour in the original palette, from 0 to 1."""
    value = web(color)
    return int(value[1:3], 16) / 255, int(value[3:5], 16) / 255, int(value[5:], 16) / 255


def text_on(fill: Color) -> Color:
    """Text colour that reads on top of ``fill``."""
    return Color.WHITE if fill in _DARK else Color.INK


@dataclass(frozen=True)
class Box:
    """A rectangle on the slide."""

    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


SLIDE_W = 13.333
SLIDE_H = 7.5

COVER_TITLE = Box(0.8, 1.55, 8.6, 1.9)
COVER_SUBTITLE = Box(0.8, 3.65, 8.6, 1.0)
TRACKER = Box(0.6, 0.36, 9.0, 0.22)
TITLE = Box(0.6, 0.66, 12.13, 0.88)
BODY = Box(0.6, 1.72, 12.13, 4.93)
FOOTER = Box(0.6, 6.78, 11.3, 0.5)  # three lines
PAGE_NUMBER = Box(12.13, 6.78, 0.6, 0.22)
PANEL_W = 3.58

COVER_TITLE_SIZE = 40.0
COVER_SUBTITLE_SIZE = 18.0
TITLE_SIZE = 24.0
BODY_SIZE = 14.0
CHART_SIZE = 11.0
SMALL_SIZE = 10.0
