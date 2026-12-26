"""The independent reviewer: a second agent that reads the deck as its readers will.

It gets the finished pages as text and as images, with the SQL behind them and
none of the author's reasoning, and it can query the marts to settle a doubt.
The author answers every finding, and a slide the reviewer still refuses at the
end doesn't go out.
"""

from __future__ import annotations

import base64
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog
from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKError,
    SdkMcpTool,
    create_sdk_mcp_server,
    tool,
)

from src.agent.glossary import build_glossary
from src.agent.options import build_agent_options
from src.agent.proforma import render_portfolio_notes
from src.agent.sdk_tools import SERVER_NAME, describe_table_tool, full_name, tool_error, tool_result
from src.agent.session import AgentSession
from src.agent.story_tools import free_form, parsed, preview, stop_unless
from src.agent.tools import run_sql
from src.config import Settings
from src.deck.builder import build_deck
from src.deck.render import RenderError, to_images, to_pdf
from src.deck.spec import Deck
from src.story.draft import describe
from src.story.markdown import write_page
from src.story.review import SUMMARY, Finding, Review, read_review, write_findings
from src.story.slides import Page
from src.story.storyline import Storyline

log = structlog.get_logger(__name__)

_PROMPT = Path(__file__).resolve().parent / "prompts" / "revisor.md"
_ROUNDS = 3  # the whole deck once, then what changed or is still refused
_QUERIES = 12

BUDGET_SHARE = 0.5  # what a review may cost, next to what writing the deck may cost


@dataclass
class Outcome:
    """What the review did, for the record, the method page and the manifest."""

    rounds: list[Review] = field(default_factory=list)
    answered: int = 0  # how many rounds of findings the author got to settle
    dropped: tuple[int, ...] = ()
    queries: list[str] = field(default_factory=list)
    cost_usd: float | None = None

    @property
    def findings(self) -> int:
        """Every point it raised, in all the readings."""
        return sum(self._raised())

    def _raised(self) -> list[int]:
        """New points in each reading: a refusal that stands was counted before."""
        counts = []
        refused: Collection[int] = ()
        for review in self.rounds:
            counts.append(
                sum(
                    finding.severity == "ajuste" or slide not in refused
                    for slide, found in review.findings().items()
                    for finding in found
                )
            )
            refused = review.findings("grave").keys()
        return counts

    def in_words(self) -> str:
        """For the method page."""
        if not self.rounds:
            return "Esta edição saiu sem a revisão do segundo agente."
        read = "Um segundo agente leu cada página contra os dados"
        if not self.findings:
            return f"{read} e não apontou problemas."
        points = "1 ponto" if self.findings == 1 else f"{self.findings} pontos"
        settled = sum(self._raised()[: self.answered])
        if not settled:
            reply = "não respondeu"
        elif settled == self.findings:
            reply = "corrigiu ou respondeu cada um"
        else:
            reply = f"corrigiu ou respondeu {settled}"
        text = f"{read} e levantou {points}. O autor {reply}."
        if out := sum(slide != SUMMARY for slide in self.dropped):
            left_out = "1 página ficou" if out == 1 else f"{out} páginas ficaram"
            text += f" {left_out} de fora."
        return text

    def record(self) -> dict[str, Any]:
        """The whole exchange, for the file with the data of the edition."""
        return {
            "rounds": [review.model_dump(mode="json") for review in self.rounds],
            "answered": self.answered,
            "dropped": list(self.dropped),
            "queries": self.queries,
            "cost_usd": self.cost_usd,
        }


class _Desk:
    """What the reviewer was asked, what it has read, and what it handed in."""

    def __init__(self) -> None:
        self.asked: Sequence[int] = ()
        self.read: set[int] = set()  # the author's queries it already has
        self.review: Review | None = None
        self.queries: list[str] = []

    def ask(self, slides: Sequence[int]) -> None:
        self.asked, self.review = slides, None

    @property
    def missing(self) -> str | None:
        return None if self.review else "The review isn't in yet. Call submit_review."

    def tools(self) -> list[SdkMcpTool[Any]]:
        @tool(
            "run_sql",
            "Run read-only BigQuery Standard SQL to settle a doubt. Queries over ~1 GiB are "
            "refused before they run.",
            {"sql": str},
        )
        async def query_marts(args: dict[str, Any]) -> dict[str, Any]:
            sql = str(args["sql"])
            try:
                result = run_sql(sql)
            except Exception as exc:
                return tool_error(str(exc))
            self.queries.append(sql)
            log.info("agent.review.query", bytes_processed=result["bytes_processed"])
            return tool_result(preview(result["rows"]))

        @tool(
            "submit_review",
            'Hand in the review. The fields are in "How to answer", in your instructions.',
            free_form("review", "a Review"),
        )
        async def submit_review(args: dict[str, Any]) -> dict[str, Any]:
            try:
                review, problems = read_review(parsed(args["review"]), self.asked)
            except ValueError as error:
                return tool_error(str(error))
            if not review:
                return tool_error("not recorded:\n" + "\n".join(f"- {p}" for p in problems))
            self.review = review
            return tool_result("Recorded. Stop here.")

        return [describe_table_tool, query_marts, submit_review]


async def review_deck(
    story: Storyline,
    author: AgentSession | None,
    settings: Settings,
    max_budget_usd: float,
    corrections: str,
) -> Outcome:
    """Have the deck reviewed and fixed, for up to ``_ROUNDS`` rounds.

    Without an ``author`` to fix it, the deck is read once. ``corrections`` are
    the errors of earlier editions, as examples. What the reviewer still refuses
    at the end is dropped, unless it was a small fix that went wrong: then the
    deck goes back to what it was. A review that breaks down doesn't stop the
    edition, but the deck says it had none.
    """
    desk, outcome = _Desk(), Outcome()
    seen: dict[int, Page] = {}
    refused: Collection[int] = ()
    # The way back to a deck with nothing refused, and the rounds settled in it.
    safe: tuple[Callable[[], None], int] | None = None
    try:
        options = _options(settings, desk, max_budget_usd, corrections)
        async with AgentSession("reviewer", options) as reviewer:
            for attempt in range(1, _ROUNDS + 1):
                sheets = story.sheets()
                asked = [n for n, page in sheets.items() if page != seen.get(n) or n in refused]
                if not asked:
                    break
                desk.ask(asked)
                answer = author.answer if author and seen else None
                await reviewer.tell(_request(story, asked, answer, desk.read))
                outcome.cost_usd = reviewer.cost_usd
                if not desk.review:
                    break
                seen = sheets
                outcome.rounds.append(desk.review)
                refused = desk.review.findings("grave").keys()
                findings = desk.review.findings()
                _log_round(attempt, asked, findings)
                if not findings or attempt == _ROUNDS or author is None or author.over:
                    break
                safe = None if refused else (story.checkpoint(), outcome.answered)
                await author.tell(_ANSWER.format(findings=write_findings(findings)))
                outcome.answered += not author.over
    except ClaudeSDKError as error:
        log.error("agent.review.broke", error=str(error))
    outcome.queries = desk.queries
    if refused and safe:
        go_back, outcome.answered = safe
        go_back()
        log.warning("agent.review.undone", slides=list(refused))
        return outcome
    outcome.dropped = _drop_refused(story, seen, refused)
    return outcome


def _drop_refused(
    story: Storyline, seen: Mapping[int, Page], refused: Collection[int]
) -> tuple[int, ...]:
    """Take out what was refused and hasn't changed since."""
    now = story.sheets()
    blocked = tuple(n for n in refused if n in now and now[n] == seen[n])
    for slide in blocked:
        if slide != SUMMARY:
            story.drop(slide)
    if blocked:
        story.reopen()  # the summary was refused, or was written for a dropped slide
        log.warning("agent.review.dropped", slides=blocked)
    return blocked


def _log_round(
    attempt: int, asked: Sequence[int], findings: Mapping[int, Sequence[Finding]]
) -> None:
    log.info(
        "agent.review.round",
        attempt=attempt,
        slides=asked,
        findings=[
            f"{slide}, {finding.severity}, {finding.kind}: {finding.problem}"
            for slide, found in findings.items()
            for finding in found
        ],
    )


_ANSWER = """\
An independent reviewer read the finished deck, without seeing your work. Settle every finding:

{findings}

Use `fix_slide` or `submit_slide` to change a slide, `drop_slide` to give it up and `close_deck` \
if the summary or the cover is affected; a deck that changed has to be closed again. If a finding \
is wrong, leave the slide as it is and say why when you finish, slide by slide, with the query \
that proves it: the reviewer will read that. Don't touch what wasn't questioned."""

_FIRST = "Review this deck. Every slide comes with its image, its text and the queries behind it."

_AGAIN = """\
The author answered. Below are the slides that changed and the ones you refused. Check whether \
your findings were settled, and whether a change brought a new problem. A reason that the data \
don't support is not a reason to accept. An `ajuste` the author turned down is closed: don't \
raise it again. Queries you have already read aren't repeated. The author says:

{answer}"""


def _request(
    story: Storyline, asked: Sequence[int], answer: str | None, read: set[int]
) -> list[dict[str, Any]]:
    """The slides to review, as content blocks: text, image, and the queries at the end.

    ``answer`` is what the author said about the last review; None on the first one.
    ``read`` are the queries sent before, and takes the ones sent now.
    """
    sheets = story.sheets()
    images = _draw(story.deck())
    printed = {slide: page for page, slide in enumerate(sheets, start=1)}  # after the cover
    blocks = [_text(_FIRST if answer is None else _AGAIN.format(answer=_quoted(answer)))]
    for slide in asked:
        blocks.append(_text(_sheet(slide, sheets[slide])))
        if images:
            blocks.append(_image(images[printed[slide]]))
    results = story.results()
    for number in sorted({query for slide in asked for query in sheets[slide].queries} - read):
        q = results[number]
        blocks.append(_text(f"## q{number}: {q.purpose}\n\n{q.sql.strip()}\n\n{preview(q.rows)}"))
        read.add(number)
    blocks.append(_text(f"Call submit_review for slides {', '.join(map(str, asked))}."))
    return blocks


def _sheet(slide: int, page: Page) -> str:
    """One page as text: what it says, what was tested, where the figures come from."""
    parts = [f"## Slide {slide}{' (summary)' if slide == SUMMARY else ''}", write_page(page.slide)]
    if page.checks:
        tests = "\n".join(f"- {check.claim}: `{check.test}`" for check in page.checks)
        parts.append(f"Tests that passed:\n{tests}")
    if page.queries:
        parts.append(f"Queries: {', '.join(f'q{number}' for number in sorted(page.queries))}")
    return "\n\n".join(parts)


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" for line in (text or "(nothing)").splitlines())


def _text(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def _image(png: bytes) -> dict[str, Any]:
    data = base64.b64encode(png).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


def _draw(deck: Deck) -> list[bytes]:
    """Every page as the reader will see it. Nothing if LibreOffice isn't there."""
    with tempfile.TemporaryDirectory(prefix="review-") as folder:
        pptx = Path(folder, "deck.pptx")
        build_deck(deck, pptx)
        try:
            return [image.read_bytes() for image in to_images(to_pdf(pptx), Path(folder, "pages"))]
        except RenderError as error:
            log.warning("agent.review.no_images", error=str(error))
            return []


def _options(
    settings: Settings, desk: _Desk, max_budget_usd: float, corrections: str
) -> ClaudeAgentOptions:
    tools = desk.tools()
    sections = {
        "How to answer": f"```ts\n{describe(Review)}\n```",
        "Fusões e migrações de carteira": render_portfolio_notes(),
        "Correções de edições anteriores": (
            "Findings like these were published and are WRONG.\n\n" + corrections
        ),
        "Glossário (dbt docs)": build_glossary(),
    }
    prompt = _PROMPT.read_text(encoding="utf-8").strip().replace("{queries}", str(_QUERIES))
    return build_agent_options(
        settings,
        system_prompt="\n\n".join([prompt, *(f"## {k}\n\n{v}" for k, v in sections.items())]),
        server=create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0", tools=tools),
        max_turns=settings.agent_max_turns,
        max_budget_usd=max_budget_usd,
        unattended=True,
        allowed_tools=[full_name(t.name) for t in tools],
        before_stopping=stop_unless(lambda: desk.missing),
    )
