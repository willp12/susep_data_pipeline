"""Entrypoint for the SUSEP insights agent.

One run writes one edition. The agent sends messages, queries and tests through
``story_tools``; the ``src.story`` package turns them into slides, and this
module publishes the result to the GCS reports bucket, the source of truth.
Local copies under `reports/` are scratch only (salvage if the upload fails).

Run locally (needs an agent provider in .env: ANTHROPIC_API_KEY,
CLAUDE_CODE_OAUTH_TOKEN or AGENT_PROVIDER=local; the Agent SDK ships its own
Claude Code CLI; the PDF needs LibreOffice):

    uv run python -m src.agent.main                    # publishes and e-mails
    uv run python -m src.agent.main --dry-run          # only writes reports/dry-run/
    uv run python -m src.agent.main --edition curta    # instead of what is due today

Guardrails: an isolated session with a default-deny tool gate (see
``options``), a turn cap and a USD budget cap (both from config), on top of the
per-query byte cap already enforced in run_sql.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKError,
    ResultMessage,
    TextBlock,
    query,
)

from src.agent.brief import build_system_prompt
from src.agent.coverage import read_coverage
from src.agent.emailer import send_report
from src.agent.history import next_mode
from src.agent.options import build_agent_options
from src.agent.providers import require_provider_credentials
from src.agent.publisher import ReportStore, publish_run, reserve_stem
from src.agent.queries import render_queries_appendix
from src.agent.report import render_report, write_edition
from src.agent.runlog import collector, get_run_log_lines
from src.agent.sdk_tools import get_query_log
from src.agent.story_tools import (
    STORY_TOOLS,
    build_story_server,
    finish_first,
    query_results,
)
from src.config import get_settings
from src.story.corrections import corrections_page, pending_batches
from src.story.edition import EDITIONS, FULL, plan_edition
from src.story.markdown import write_deck
from src.story.storyline import Storyline

log = structlog.get_logger(__name__)

_REPORTS_DIR = Path(__file__).resolve().parents[2] / "reports"

_USER_PROMPT = "Escreva a edição de hoje, do primeiro ao último slide, e feche o deck."


async def _prompt_stream() -> AsyncIterator[dict[str, Any]]:
    """Yield the user prompt as a streaming message.

    can_use_tool requires streaming input mode, so the prompt must be an async
    iterable rather than a plain string. We emit one user message; the SDK ends
    input once this generator is exhausted.
    """
    yield {
        "type": "user",
        "session_id": "",
        "message": {"role": "user", "content": _USER_PROMPT},
        "parent_tool_use_id": None,
    }


@dataclass
class _Session:
    """What one agent session leaves behind, besides the slides."""

    model: str
    cost_usd: float | None = None
    last_words: str = ""


async def _write_story(story: Storyline, options: ClaudeAgentOptions, model: str) -> _Session:
    """Let the agent write. A session cut short still counts if it left a deck."""
    session = _Session(model)
    try:
        async for message in query(prompt=_prompt_stream(), options=options):
            if isinstance(message, AssistantMessage):
                session.model = message.model or session.model
                for block in message.content:
                    if isinstance(block, TextBlock):
                        session.last_words = block.text
            elif isinstance(message, ResultMessage):
                session.cost_usd = message.total_cost_usd
                log.info(
                    "agent.run.result",
                    cost_usd=message.total_cost_usd,
                    num_turns=message.num_turns,
                    is_error=message.is_error,
                )
    except ClaudeSDKError as error:
        # The budget ran out, usually. Every slide accepted so far is complete.
        if not story.publishable:
            raise
        log.warning("agent.run.cut_short", error=str(error), slides=len(story.pages))
    if not story.closed:
        log.warning("agent.run.not_closed", last_words=session.last_words[-500:])
    return session


async def run_agent(*, dry_run: bool = False, edition: str | None = None) -> dict[str, Any]:
    """Write one edition and publish it. Returns run metadata.

    ``edition`` is "completa" or "curta"; by default, whatever is due today.
    With ``dry_run`` the run still reads the bucket (history, mode) but stops
    after the local copies: nothing is published and no e-mail goes out.
    """
    settings = get_settings()
    require_provider_credentials(settings)
    if not settings.gcp_project_id:
        raise RuntimeError("GCP_PROJECT_ID not set — populate .env.")

    today = datetime.now(UTC).date()
    store = ReportStore()
    manifest = store.load_manifest()
    coverage = read_coverage()
    due = EDITIONS[edition] if edition else plan_edition(manifest, coverage, today)
    if due is None:
        log.info("agent.run.skipped", reason="an edition already went out today")
        return {"skipped": "já saiu uma edição hoje; use --edition para fazer outra"}
    mode = "panorama" if due is FULL else next_mode(manifest)
    pending = pending_batches(manifest)

    story = Storyline(due, coverage, query_results)
    options = build_agent_options(
        settings,
        system_prompt=build_system_prompt(
            edition=due, mode=mode, coverage=coverage, today=today, store=store, pending=pending
        ),
        server=build_story_server(story),
        max_turns=settings.agent_max_turns,
        max_budget_usd=settings.agent_max_budget_usd * due.budget,
        unattended=True,
        allowed_tools=STORY_TOOLS,
        before_stopping=finish_first(story),
    )
    log.info(
        "agent.run.start",
        edition=due.name,
        mode=mode,
        model=settings.agent_model,
        effort=options.effort,
        provider=settings.agent_provider,
        dry_run=dry_run,
    )
    session = await _write_story(story, options, settings.agent_model)

    deck = story.deck(corrections=[corrections_page(batch, coverage) for batch in pending])
    # Read again: this run took minutes, and another one may have published.
    stem = reserve_stem(today, store.load_manifest())
    query_log = get_query_log()
    facts = {
        "edition": due.name,
        "mode": mode,
        "period": f"{coverage.latest_month:%Y-%m}",
        "loaded_on": coverage.loaded_on.isoformat(),
        "model": session.model,
        "cost_usd": session.cost_usd,
        "queries_run": len(query_log),
    }
    files = write_edition(
        _REPORTS_DIR / "dry-run" if dry_run else _REPORTS_DIR,
        stem,
        deck=deck,
        record=story.record(deck),
        report=render_report(stem, write_deck(deck), facts),
        queries=render_queries_appendix(stem, query_log),
        log_lines=get_run_log_lines(),
    )
    outcome = {**facts, "files": [str(file) for file in files.values()]}
    if dry_run:
        return {"dry_run": True, **outcome}

    entry = publish_run(
        store,
        stem=stem,
        report_date=today,
        files=files,
        facts={
            **facts,
            "titles": [page.slide.title for page in story.pages],
            "questions": story.questions,
            "corrections": [batch.id for batch in pending],
        },
    )

    # Best-effort by design: the edition is already published, so a failed or
    # unconfigured send must not fail the run.
    email_status = send_report(
        stem=stem,
        body=write_deck(deck, data=False),
        files=[files[key] for key in ("pdf_path", "pptx_path", "queries_path") if key in files],
    )
    return {
        "bucket": store.bucket_name,
        "report_path": entry["report_path"],
        "email_status": email_status,
        **outcome,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera a edição de insights da SUSEP.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="gera só as cópias locais em reports/dry-run/: não publica nem envia e-mail",
    )
    parser.add_argument(
        "--edition",
        choices=list(EDITIONS),
        help="força uma edição; sem isto, a completa sai quando entra mês novo",
    )
    args = parser.parse_args(argv)
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            collector,  # buffers events for logs/<stem>.jsonl
            structlog.dev.ConsoleRenderer(),
        ]
    )
    try:
        result = asyncio.run(run_agent(dry_run=args.dry_run, edition=args.edition))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("---")
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
