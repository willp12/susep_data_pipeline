"""Findings of earlier editions that a slide proves wrong.

An edition that contradicts an older one says so at the top of the slide, and
quotes it in the footer. The quote is looked up in what was published, because
correcting what nobody said would mislead twice. The manifest keeps each
retraction, and from then on every agent reads it (see ``corrections``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date

from pydantic import Field

from src.deck.spec import Model
from src.story.results import StoryError
from src.story.text import plain

_FEWEST_WORDS = 4  # below this, the reader can't tell which finding it was


class Retraction(Model):
    """A finding of an earlier edition that this slide proves wrong."""

    edition: str = Field(description='as the history lists it, e.g. "2026-12-15_2"')
    said: str = Field(description="what it said, word for word, up to 20 words")


def check_quote(item: Retraction, published: Callable[[str], str]) -> None:
    """Complain unless that edition says it. ``published`` returns the text of an edition."""
    try:
        text = published(item.edition)
    except (FileNotFoundError, ValueError):
        raise StoryError(f"there is no edition {item.edition}; the history lists them") from None
    quote = plain(item.said)
    if len(quote.split()) < _FEWEST_WORDS:
        raise StoryError(f'"{item.said}" is too short; quote the whole finding')
    if quote not in plain(text):
        raise StoryError(
            f'edition {item.edition} doesn\'t say "{item.said}"; copy its words, without cuts '
            "(`read_report` has the text)"
        )


def label(items: Sequence[Retraction]) -> str:
    """For the top of the slide."""
    days = " e ".join(dict.fromkeys(map(_day, items)))
    return f"corrige a edição de {days}"


def erratum(items: Sequence[Retraction]) -> str:
    """For the footer of the slide."""
    return ". ".join(f"Corrige a edição de {_day(item)}: “{item.said}”" for item in items)


def _day(item: Retraction) -> str:
    return f"{date.fromisoformat(item.edition[:10]):%d/%m/%Y}"
