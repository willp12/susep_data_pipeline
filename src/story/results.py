"""Query results a story can point to, and the way to point to them.

A reference names a query, a row and a column: ``q3.total`` when the query has
a single row, ``q3[Automóvel].premio`` when the first column identifies the
row, ``q3[Automóvel|3T26].premio`` when it takes the first two, and
``q3[last].bruta`` for the last row.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from difflib import get_close_matches
from typing import Any

REFERENCE = re.compile(r"\bq(?P<number>\d+)(?:\[(?P<row>[^\]]+)\])?\.(?P<column>\w+)")

MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


class StoryError(ValueError):
    """Something in the story that its author has to fix."""


def as_date(value: Any) -> date | None:
    """Dates reach the story as ISO text, because tool results are JSON."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    return None


def month_name(day: date) -> str:
    return f"{MONTHS[day.month - 1]}/{day:%y}"


def quarter_name(day: date) -> str:
    return f"{(day.month - 1) // 3 + 1}T{day:%y}"


@dataclass(frozen=True)
class Result:
    """What one query returned. The rows stay here; the agent only sees a preview."""

    number: int
    purpose: str
    sql: str
    rows: Sequence[Mapping[str, Any]]

    @property
    def columns(self) -> list[str]:
        return list(self.rows[0]) if self.rows else []

    def column(self, name: str) -> list[Any]:
        if name not in self.columns:
            raise StoryError(f"q{self.number} has no column {name}; it has {self._listing()}")
        return [row[name] for row in self.rows]

    def row(self, key: str | None) -> Mapping[str, Any]:
        """The row a reference points to."""
        if not self.rows:
            raise StoryError(f"q{self.number} returned no rows")
        if key is None:
            if len(self.rows) > 1:
                raise StoryError(
                    f"q{self.number} has {len(self.rows)} rows, so say which one: "
                    f"q{self.number}[{self._keys(1)[0]}] or q{self.number}[last]"
                )
            return self.rows[0]
        if key in ("first", "last"):
            return self.rows[0 if key == "first" else -1]
        wanted = [part.strip().casefold() for part in key.split("|")]
        found = [
            row
            for row in self.rows
            if all(
                part in _spellings(value)
                for part, value in zip(wanted, list(row.values()), strict=False)
            )
        ]
        if len(wanted) > len(self.columns) or not found:
            keys = self._keys(len(wanted))
            near = get_close_matches(key, keys, n=3) or keys[:8]
            raise StoryError(f"q{self.number} has no row [{key}]; try {', '.join(near)}")
        if len(found) > 1:
            raise StoryError(
                f"q{self.number}[{key}] matches {len(found)} rows; add the next column, "
                f"as in q{self.number}[{self._keys(len(wanted) + 1)[0]}]"
            )
        return found[0]

    def _keys(self, size: int) -> list[str]:
        """The rows' own keys, as a reference would spell them."""
        keys = ("|".join(str(value) for value in list(row.values())[:size]) for row in self.rows)
        return list(dict.fromkeys(keys))

    def _listing(self) -> str:
        return ", ".join(self.columns) or "no columns, because it returned no rows"


def _spellings(value: Any) -> set[str]:
    """Accepted ways to write a key. A month can also be written as it's printed."""
    names = {str(value).strip().casefold()}
    if day := as_date(value):
        names |= {f"{day:%Y-%m}", month_name(day), quarter_name(day).casefold()}
    return names


class Reader:
    """Looks values up for one slide, and remembers which queries it used.

    Problems are collected instead of raised, so the author gets all of them at
    once and fixes the slide in one go.
    """

    def __init__(self, results: Mapping[int, Result]) -> None:
        self._results = results
        self.used: set[int] = set()
        self.problems: list[str] = []
        self.remarks: list[str] = []  # what the reader has to know, printed in the note

    def result(self, number: int) -> Result:
        if number not in self._results:
            known = ", ".join(f"q{n}" for n in sorted(self._results)) or "none yet"
            raise StoryError(f"there is no q{number}; queries that worked: {known}")
        self.used.add(number)
        return self._results[number]

    def value(self, reference: str) -> Any:
        match = REFERENCE.fullmatch(reference.strip())
        if not match:
            raise StoryError(f'"{reference}" is not a reference; write q3.column or q3[row].column')
        result = self.result(int(match["number"]))
        result.column(match["column"])  # complains about a wrong column before the row
        return result.row(match["row"])[match["column"]]

    def figure(self, reference: str) -> float:
        value = self.value(reference)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise StoryError(f"{reference} is {value!r}, not a number")
        return float(value)
