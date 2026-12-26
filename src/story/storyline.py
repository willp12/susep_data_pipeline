"""The deck while it is being written.

The agent sends one slide at a time. Each is resolved on arrival, and only the
ones that pass get in, so whatever this object holds can be published.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import structlog
from pydantic import ValidationError

from src.deck.spec import Block, CoverSlide, Deck, SummarySlide
from src.story.draft import ClosingDraft, CoverDraft, SlideDraft
from src.story.edition import Edition
from src.story.markdown import write_page
from src.story.method import method_page
from src.story.results import Reader, Result, StoryError
from src.story.retractions import label
from src.story.review import SUMMARY
from src.story.slides import Coverage, Page, Verdict, explain, resolve_slide, resolve_summary

log = structlog.get_logger(__name__)

DECK_TITLE = "Mercado segurador brasileiro"

_MONTHS = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)


@dataclass(frozen=True)
class Reply:
    """What the agent hears back."""

    accepted: bool
    text: str


class UnfinishedDeckError(RuntimeError):
    """The run ended without enough accepted slides to publish."""


def _nothing_published(edition: str) -> str:
    raise FileNotFoundError(edition)


class Storyline:
    def __init__(
        self,
        edition: Edition,
        coverage: Coverage,
        results: Callable[[], Mapping[int, Result]],
        published: Callable[[str], str] = _nothing_published,
    ) -> None:
        """``published`` returns the text of an earlier edition."""
        self.edition = edition
        self.coverage = coverage
        self.results = results
        self.published = published
        self.appendix: Sequence[Page] = ()  # written by code, printed after the agent's slides
        self._pages: dict[int, Page] = {}
        self._drafts: dict[int, dict[str, Any]] = {}
        self._rejected: set[int] = set()
        self._closing: tuple[Page, ClosingDraft, tuple[float, ...]] | None = None

    # --- what the agent does ---

    def submit(self, position: int, raw: Mapping[str, Any]) -> Reply:
        """Try a slide in one position of the deck, replacing whatever was there."""
        last = self.edition.slides[1]
        if not 1 <= position <= last:
            return Reply(False, f"position goes from 1 to {last} in this edition")
        self._drafts[position] = dict(raw)
        verdict = self._resolve(raw)
        if not verdict.page:
            self._rejected.add(position)
            log.info("story.slide.rejected", position=position, problems=verdict.problems)
            return Reply(False, _listing(f"slide {position} is not in the deck yet", verdict))
        self._rejected.discard(position)
        self._pages[position] = verdict.page
        self.reopen()
        log.info("story.slide.accepted", position=position, title=verdict.page.slide.title)
        reads = write_page(verdict.page.slide, data=False)
        return Reply(True, f"slide {position} accepted. It reads:\n\n{reads}")

    def fix(self, position: int, changes: Mapping[str, Any]) -> Reply:
        """Resubmit a slide with some of its fields replaced."""
        if position not in self._drafts:
            return Reply(False, f"there is no slide {position} to fix; use submit_slide")
        return self.submit(position, {**self._drafts[position], **changes})

    def drop(self, position: int) -> Reply:
        self._drafts.pop(position, None)
        self._pages.pop(position, None)
        self._rejected.discard(position)
        self.reopen()
        return Reply(True, f"position {position} is empty. {self._progress()}")

    def reopen(self) -> None:
        """Forget the summary: it was written for other slides."""
        self._closing = None

    def checkpoint(self) -> Callable[[], None]:
        """Remember the deck as it is now. What comes back returns to it."""
        pages, drafts, rejected = dict(self._pages), dict(self._drafts), set(self._rejected)
        closing = self._closing

        def undo() -> None:
            self._pages, self._drafts, self._rejected = pages, drafts, rejected
            self._closing = closing

        return undo

    def close(self, raw: Mapping[str, Any]) -> Reply:
        """Try the summary and the cover. Accepting them ends the deck."""
        if self._rejected:
            waiting = ", ".join(str(position) for position in sorted(self._rejected))
            return Reply(False, f"slides still rejected: {waiting}. Fix or drop them first")
        if not self.publishable:
            return Reply(False, f"not closed: too few slides. {self._progress()}")
        try:
            draft = ClosingDraft.model_validate(raw)
            bars = self._cover_bars(draft.cover)
        except ValidationError as error:
            return Reply(False, _listing("not closed", Verdict(problems=tuple(explain(error)))))
        except StoryError as error:
            return Reply(False, f"not closed: cover: {error}")
        verdict = resolve_summary(draft, self.results(), self.coverage)
        if not verdict.page:
            log.info("story.closing.rejected", problems=verdict.problems)
            return Reply(False, _listing("not closed", verdict))
        self._closing = (verdict.page, draft, bars)
        log.info("story.closed", title=verdict.page.slide.title)
        reads = write_page(verdict.page.slide)
        return Reply(True, f"deck closed. The summary reads:\n\n{reads}\n\nStop here.")

    def _resolve(self, raw: Mapping[str, Any]) -> Verdict:
        try:
            draft = SlideDraft.model_validate(raw)
        except ValidationError as error:
            return Verdict(problems=tuple(explain(error)))
        return resolve_slide(draft, self.results(), self.coverage, self.published)

    def _cover_bars(self, draft: CoverDraft) -> tuple[float, ...]:
        reader = Reader(self.results())
        values = reader.result(draft.query).column(draft.column)
        bars = [float(v) for v in values if isinstance(v, int | float) and v >= 0]
        if len(bars) != len(values) or len(bars) < 6 or not any(bars):
            raise StoryError(f"q{draft.query}.{draft.column} needs 6 or more positive numbers")
        return tuple(bars)

    def _progress(self) -> str:
        least, most = self.edition.slides
        return f"{len(self._pages)} accepted; this edition takes {least} to {most}"

    # --- what the pipeline reads ---

    @property
    def closed(self) -> bool:
        return self._closing is not None

    @property
    def missing(self) -> str | None:
        """What still stands between the agent and a finished deck."""
        if self.closed:
            return None
        if not self.publishable:
            return f"The deck isn't done: {self._progress()}. Send the missing slides."
        return f"The deck isn't closed: {self._progress()}. Call close_deck."

    @property
    def pages(self) -> list[Page]:
        """Accepted slides in order, each with its section numbered."""
        ordered = [self._pages[position] for position in sorted(self._pages)]
        sections = list(dict.fromkeys(page.slide.tracker for page in ordered))
        return [_number_section(page, sections) for page in ordered]

    def sheets(self) -> dict[int, Page]:
        """What a reviewer reads, in the order of the deck: the summary and the slides."""
        slides = {position: self._pages[position] for position in sorted(self._pages)}
        return {SUMMARY: self._summary(), **slides}

    @property
    def questions(self) -> list[str]:
        return list(self._closing[1].questions) if self._closing else []

    @property
    def asides(self) -> dict[int, Page]:
        """Pages the summary may not mention, by number: corrections and what code wrote."""
        code = len(self._pages) + 3  # after the cover, the summary and the agent's slides
        return {n: page for n, page in self._numbered().items() if n >= code or page.corrects}

    @property
    def retractions(self) -> list[dict[str, str]]:
        """What this edition corrects in earlier ones, for the manifest."""
        return [
            {**item.model_dump(), "shown": page.slide.title}
            for page in self.pages
            for item in page.corrects
        ]

    @property
    def publishable(self) -> bool:
        """Whether what was accepted so far makes a deck, closed or not."""
        return len(self._pages) >= self.edition.slides[0]

    def deck(self, review: str = "") -> Deck:
        """Cover, summary, pages, appendix and the method page.

        A run cut short by its budget still publishes the pages that passed: the
        summary then lists their titles.
        """
        if not self.publishable:
            raise UnfinishedDeckError(f"the run ended early: {self._progress()}")
        month = f"{self.coverage.latest_month:%Y-%m}"
        pages = self._numbered()
        slides = (
            self._cover(),
            *(page.slide for page in pages.values()),
            method_page(pages, self.results(), self.coverage, review),
        )
        return Deck(title=f"{DECK_TITLE} {month}", slides=slides)

    def record(self, deck: Deck) -> dict[str, Any]:
        """Everything behind the deck: tests, queries and their rows."""
        numbered = self._numbered()
        used = sorted({query for page in numbered.values() for query in page.queries})
        results = self.results()
        return {
            "edition": self.edition.name,
            "period": f"{self.coverage.latest_month:%Y-%m}",
            "loaded_on": self.coverage.loaded_on.isoformat(),
            "closed": self.closed,
            "questions": self.questions,
            "deck": deck.model_dump(mode="json"),
            "pages": [
                {
                    "page": number,
                    "queries": sorted(page.queries),
                    "checks": [check.model_dump() for check in page.checks],
                }
                for number, page in numbered.items()
            ],
            "queries": [
                {"query_no": q.number, "purpose": q.purpose, "sql": q.sql, "rows": list(q.rows)}
                for q in (results[number] for number in used)
            ],
        }

    def _numbered(self) -> dict[int, Page]:
        """Every page but the cover and the method, under the number printed on it."""
        return dict(enumerate([self._summary(), *self.pages, *self.appendix], start=2))

    def _summary(self) -> Page:
        return self._closing[0] if self._closing else _titles_as_summary(self.pages, self.coverage)

    def _cover(self) -> CoverSlide:
        latest = self.coverage.latest_month
        subtitle = f"Edição {self.edition.name}, com dados até {_month_in_full(latest)}"
        if self.coverage.caveat:
            subtitle += f"\n{self.coverage.caveat}"
        source = f"Dados públicos SUSEP/SES, carga de {self.coverage.loaded_on:%d/%m/%Y}"
        bars: tuple[float, ...] = ()
        if self._closing:
            _, closing, bars = self._closing
            source = f"Barras: {closing.cover.caption.rstrip('.')}. {source}"
        return CoverSlide(
            title=DECK_TITLE,
            subtitle=subtitle,
            bars=bars,
            caption=source,
        )


def _month_in_full(day: date) -> str:
    return f"{_MONTHS[day.month - 1]} de {day.year}"


def _number_section(page: Page, sections: Sequence[str]) -> Page:
    tracker = f"{sections.index(page.slide.tracker) + 1}  {page.slide.tracker}"
    if page.corrects:
        tracker += f" · {label(page.corrects)}"
    return replace(page, slide=page.slide.model_copy(update={"tracker": tracker}))


def _titles_as_summary(pages: Sequence[Page], coverage: Coverage) -> Page:
    blocks = tuple(
        Block(
            number=f"p. {number}",
            heading=page.slide.title,
            text=page.slide.tracker.lstrip("0123456789 "),
        )
        for number, page in enumerate(pages[:4], start=3)
    )
    slide = SummarySlide(
        tracker="Sumário executivo",
        title="O que esta edição mostra",
        source=coverage.source(),
        blocks=blocks,
    )
    return Page(slide, frozenset())


def _listing(headline: str, verdict: Verdict) -> str:
    problems = "\n".join(f"- {problem}" for problem in verdict.problems)
    return f"{headline}:\n{problems}"
