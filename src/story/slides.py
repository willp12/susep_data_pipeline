"""Resolves one slide: fills it, tests it and measures it.

Everything wrong comes back at once, in words the author can act on. A slide
that passes has no typed figures, no false claims and no text that overflows.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.deck.builder import build_deck
from src.deck.spec import (
    Block,
    ContentSlide,
    Deck,
    Exhibit,
    Panel,
    PanelItem,
    Slide,
    SummarySlide,
)
from src.deck.theme import Color
from src.story.charts import resolve_chart
from src.story.claims import Check, run_check
from src.story.draft import ClosingDraft, ExhibitDraft, SlideDraft
from src.story.results import Reader, Result, StoryError
from src.story.retractions import Retraction, check_quote, erratum
from src.story.text import fill

# Words that claim something no single figure shows. In a headline they need a test.
_STRONG = re.compile(
    r"\b(maior(?:es)?|menor(?:es)?|recordes?|únic[oa]s?|só|somente|apenas"
    r"|primeir[oa]s?(?! (?:tri|sem)estre)|dobr(?:ou|aram|o)|triplic\w+|metade"
    r"|lider(?:a|am|ou)|líder(?:es)?|tod[oa]s|nenhum\w?|ninguém|nunca|sempre"
    r"|acima|abaixo|inédit[oa]s?|históric[oa]s?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Coverage:
    """What the data covers. It goes into the source line of every slide."""

    latest_month: date
    loaded_on: date
    insurers: int  # with premium in the last 12 months
    unchecked_since: date | None = None  # when they last had all of SUSEP's, if not this week

    @property
    def caveat(self) -> str:
        """What the reader has to know when the data may be behind SUSEP's."""
        if not self.unchecked_since:
            return ""
        return (
            f"Dados conferidos com a SUSEP em {self.unchecked_since:%d/%m/%Y}: "
            "pode haver mais novos"
        )

    def source(self, note: str = "", queries: Collection[int] = ()) -> str:
        cited = ""
        if queries:
            numbers = ", ".join(str(number) for number in sorted(queries))
            cited = f"; {'query' if len(queries) == 1 else 'queries'} {numbers}"
        text = f"Fonte: SUSEP/SES, carga de {self.loaded_on:%d/%m/%Y}{cited}"
        return f"{note.rstrip('. ')}. {text}" if note else text


@dataclass(frozen=True)
class Page:
    """An accepted slide, with what proves it."""

    slide: ContentSlide | SummarySlide
    queries: frozenset[int]
    checks: tuple[Check, ...] = ()
    corrects: tuple[Retraction, ...] = ()


@dataclass(frozen=True)
class Verdict:
    """The page, or what its author has to fix."""

    page: Page | None = None
    problems: tuple[str, ...] = ()


def resolve_slide(
    draft: SlideDraft,
    results: Mapping[int, Result],
    coverage: Coverage,
    published: Callable[[str], str],
) -> Verdict:
    """``published`` returns the text of an earlier edition, for the slides that correct one."""
    reader = Reader(results)
    title = fill(draft.title, reader, "title")
    items = draft.panel.items if draft.panel else ()
    parts = {
        "tracker": draft.section,
        "title": title,
        "exhibits": tuple(
            _exhibit(exhibit, reader, f"exhibit {number}")
            for number, exhibit in enumerate(draft.exhibits, start=1)
        ),
        "panel": draft.panel
        and Panel(
            title=draft.panel.title,
            items=tuple(
                PanelItem(
                    heading=fill(item.heading, reader, f"panel item {number}"),
                    text=fill(item.text, reader, f"panel item {number}"),
                )
                for number, item in enumerate(items, start=1)
            ),
        ),
        "split": draft.split,
    }
    for item in draft.corrects:
        try:
            check_quote(item, published)
        except StoryError as error:
            reader.problems.append(f"corrects: {error}")
    if draft.corrects and not reader.problems:
        reader.remarks.append(erratum(draft.corrects))
    headlines = [draft.title, *(item.heading for item in items)]
    verdict = _judge(ContentSlide, parts, draft, headlines, reader, coverage)
    if verdict.page:
        return Verdict(replace(verdict.page, corrects=draft.corrects))
    return verdict


def resolve_summary(
    draft: ClosingDraft, results: Mapping[int, Result], coverage: Coverage
) -> Verdict:
    reader = Reader(results)
    title = fill(draft.title, reader, "title")
    parts = {
        "tracker": "Sumário executivo",
        "title": title,
        "blocks": tuple(
            Block(
                number=fill(block.number, reader, f"block {number}"),
                heading=fill(block.heading, reader, f"block {number}").removesuffix("."),
                text=fill(block.text, reader, f"block {number}"),
                color=Color(block.color),
            )
            for number, block in enumerate(draft.blocks, start=1)
        ),
    }
    headlines = [draft.title, *(block.heading for block in draft.blocks)]
    return _judge(SummarySlide, parts, draft, headlines, reader, coverage)


def _exhibit(draft: ExhibitDraft, reader: Reader, where: str) -> Exhibit | None:
    title = fill(draft.title, reader, f"{where}, title")
    unit = fill(draft.unit, reader, f"{where}, unit")
    text = tuple(fill(sentence, reader, f"{where}, text") for sentence in draft.text)
    try:
        visual = resolve_chart(draft.chart, unit, reader, where)
        return Exhibit(title=title, unit=unit, visual=visual, text=text)
    except StoryError as error:
        reader.problems.append(f"{where}, {draft.chart.kind}: {error}")
    except ValidationError as error:
        reader.problems.extend(f"{where}, {draft.chart.kind}: {line}" for line in explain(error))
    return None


def _judge(
    kind: type[ContentSlide] | type[SummarySlide],
    parts: Mapping[str, Any],
    draft: SlideDraft | ClosingDraft,
    headlines: Sequence[str],
    reader: Reader,
    coverage: Coverage,
) -> Verdict:
    note = ". ".join(
        text.rstrip(". ") for text in (fill(draft.note, reader, "note"), *reader.remarks) if text
    )
    _test_claims(draft.checks, headlines, reader)
    if reader.problems:
        return Verdict(problems=tuple(reader.problems))
    try:
        slide = kind(
            **parts,
            source=coverage.source(note, reader.used),
            notes=trace([reader.result(number) for number in sorted(reader.used)], draft.checks),
        )
    except ValidationError as error:
        return Verdict(problems=tuple(explain(error)))
    if problems := _overflow(slide):
        return Verdict(problems=tuple(problems))
    return Verdict(Page(slide, frozenset(reader.used), draft.checks))


def _test_claims(checks: Sequence[Check], headlines: Sequence[str], reader: Reader) -> None:
    for check in checks:
        run_check(check, reader)
    claimed = {word.casefold() for check in checks for word in re.findall(r"\w+", check.claim)}
    for headline in headlines:
        for word in dict.fromkeys(match[0] for match in _STRONG.finditer(headline)):
            if word.casefold() not in claimed:
                reader.problems.append(
                    f'"{word}" in "{headline}" is a claim: add a check whose claim quotes '
                    "that word, or say it another way"
                )


def trace(queries: Iterable[Result], checks: Sequence[Check] = ()) -> str:
    """Speaker notes: the tests this slide passed and the SQL behind it."""
    parts = ["Rastreabilidade"]
    if checks:
        tested = "\n".join(f"- {check.claim}: {check.test}" for check in checks)
        parts.append(f"Afirmações testadas\n{tested}")
    parts.extend(
        f"Query {q.number}: {q.purpose} ({len(q.rows)} linhas)\n{q.sql.strip()}" for q in queries
    )
    return "\n\n".join(parts)


def _overflow(slide: Slide) -> list[str]:
    """What the engine says doesn't fit on the page."""
    with tempfile.TemporaryDirectory(prefix="slide-") as folder:
        problems = build_deck(Deck(title="-", slides=(slide,)), Path(folder, "slide.pptx"))
    return [problem.removeprefix("slide 1: ") for problem in problems]


def explain(error: ValidationError, limit: int = 8) -> list[str]:
    """Pydantic's errors in one line each: where, and what's wrong."""
    lines = []
    for item in error.errors()[:limit]:
        place = ".".join(str(part) for part in item["loc"])
        message = item["msg"].removeprefix("Value error, ")
        lines.append(f"{place}: {message}" if place else message)
    return lines
