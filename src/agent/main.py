"""Entrypoint for the SUSEP insights agent.

One run writes one edition. The agent sends messages, queries and tests through
``story_tools``, and the ``src.story`` package turns them into slides. A second
agent reviews the deck (see ``reviewer``), and this module publishes the result
to the GCS reports bucket, the source of truth. Local copies under `reports/`
are scratch only (salvage if the upload fails).

Run locally (needs an agent provider in .env: ANTHROPIC_API_KEY,
CLAUDE_CODE_OAUTH_TOKEN or AGENT_PROVIDER=local; the Agent SDK ships its own
Claude Code CLI; the PDF needs LibreOffice):

    uv run python -m src.agent.main                    # publishes and e-mails
    uv run python -m src.agent.main --dry-run          # only writes reports/dry-run/
    uv run python -m src.agent.main --edition curta    # instead of what is due today

Guardrails: isolated sessions with a default-deny tool gate (see ``options``),
a turn cap and a USD budget cap for each one (from config), on top of the
per-query byte cap already enforced in run_sql.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from claude_agent_sdk import ClaudeAgentOptions

from src.agent.brief import build_system_prompt
from src.agent.coverage import read_coverage
from src.agent.emailer import send_report
from src.agent.history import next_mode, read_report
from src.agent.options import build_agent_options
from src.agent.providers import require_provider_credentials
from src.agent.publisher import ReportStore, publish_run, reserve_stem
from src.agent.pulse import read_pulse
from src.agent.queries import render_queries_appendix
from src.agent.report import render_report, write_edition
from src.agent.reviewer import BUDGET_SHARE, Outcome, review_deck
from src.agent.runlog import collector, get_run_log_lines
from src.agent.sdk_tools import get_query_log
from src.agent.session import AgentSession
from src.agent.story_tools import STORY_TOOLS, build_story_server, query_results, stop_unless
from src.config import Settings, get_settings
from src.story.corrections import corrections_page, pending_batches, render_corrections
from src.story.edition import EDITIONS, FULL, plan_edition
from src.story.mail import write_mail
from src.story.markdown import write_deck
from src.story.pulse import pulse_page
from src.story.storyline import Storyline, UnfinishedDeckError

log = structlog.get_logger(__name__)

_REPORTS_DIR = Path(__file__).resolve().parents[2] / "reports"

_USER_PROMPT = "Escreva a edição de hoje, do primeiro ao último slide, e feche o deck."


async def _write_and_review(
    story: Storyline,
    options: ClaudeAgentOptions,
    settings: Settings,
    review_budget_usd: float,
    corrections: str,
) -> tuple[AgentSession, Outcome]:
    """One agent writes the deck, another reviews it, and the first one fixes it.

    A session cut short by its budget still counts if it left enough slides:
    every one that was accepted is complete.
    """
    async with AgentSession("author", options) as author:
        await author.tell(_USER_PROMPT)
        if not story.publishable:
            raise UnfinishedDeckError(f"{story.missing} ({author.trouble or author.answer[-500:]})")
        review = await review_deck(story, author, settings, review_budget_usd, corrections)
    if not story.publishable:
        raise UnfinishedDeckError(f"the reviewer refused slides {review.dropped}. {story.missing}")
    if not story.closed:
        log.warning("agent.run.not_closed", trouble=author.trouble, answer=author.answer[-500:])
    return author, review


async def run_agent(*, dry_run: bool = False, edition: str | None = None) -> dict[str, Any]:
    """Write one edition and publish it. Returns run metadata.

    ``edition`` is "completa" or "curta"; by default, whatever is due today.
    With ``dry_run`` the run still reads the bucket (history, mode) but stops
    after the local copies, the e-mail among them: nothing is published or sent.
    """
    settings = get_settings()
    require_provider_credentials(settings)
    if not settings.gcp_project_id:
        raise RuntimeError("GCP_PROJECT_ID not set — populate .env.")

    today = datetime.now(UTC).date()
    store = ReportStore()
    manifest = store.load_manifest()
    coverage = read_coverage(today)
    due = EDITIONS[edition] if edition else plan_edition(manifest, coverage, today)
    if due is None:
        log.info("agent.run.skipped", reason="this week's edition already went out")
        return {"skipped": "a edição desta semana já saiu; use --edition para fazer outra"}
    mode = "panorama" if due is FULL else next_mode(manifest)
    corrections, pending = render_corrections(manifest), pending_batches(manifest)

    story = Storyline(due, coverage, query_results, lambda stem: read_report(stem, store=store))
    server = build_story_server(story)  # starts the query log, where the pulse comes first
    pulse = read_pulse(coverage.latest_month)
    story.appendix = [
        pulse_page(pulse, coverage),
        *(corrections_page(batch, coverage) for batch in pending),
    ]
    budget_usd = settings.agent_max_budget_usd * due.budget
    options = build_agent_options(
        settings,
        system_prompt=build_system_prompt(
            edition=due,
            mode=mode,
            coverage=coverage,
            today=today,
            manifest=manifest,
            pulse=pulse,
            corrections=corrections,
            pending=pending,
        ),
        server=server,
        max_turns=settings.agent_max_turns,
        max_budget_usd=budget_usd,
        unattended=True,
        allowed_tools=STORY_TOOLS,
        before_stopping=stop_unless(lambda: story.missing),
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
    author, review = await _write_and_review(
        story, options, settings, budget_usd * BUDGET_SHARE, corrections
    )

    deck = story.deck(review.in_words())
    # Read again: this run took minutes, and another one may have published.
    stem = reserve_stem(today, store.load_manifest())
    query_log = get_query_log()
    costs = [cost for cost in (author.cost_usd, review.cost_usd) if cost is not None]
    facts = {
        "edition": due.name,
        "mode": mode,
        "period": f"{coverage.latest_month:%Y-%m}",
        "loaded_on": coverage.loaded_on.isoformat(),
        "model": author.model,
        "cost_usd": round(sum(costs), 4) if costs else None,
        "queries_run": len(query_log),
        "reviewed": bool(review.rounds),
        "review_findings": review.findings,
        "slides_dropped": len(review.dropped),
    }
    files = write_edition(
        _REPORTS_DIR / "dry-run" if dry_run else _REPORTS_DIR,
        stem,
        deck=deck,
        record={**story.record(deck), "review": review.record()},
        report=render_report(stem, write_deck(deck), facts),
        queries=render_queries_appendix(stem, query_log),
        log_lines=get_run_log_lines(),
    )
    outcome = {**facts, "files": [str(file) for file in files.values()]}
    attached = [files[key] for key in ("pdf_path", "pptx_path", "queries_path") if key in files]
    if dry_run:
        email = files["report_path"].with_suffix(".html")
        email.write_text(write_mail(story, deck, today, attached).html, encoding="utf-8")
        return {"dry_run": True, **outcome, "email": str(email)}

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
            "retractions": story.retractions,
        },
    )

    # Best-effort by design: the edition is already published, so a failed or
    # unconfigured send must not fail the run.
    email_status = send_report(write_mail(story, deck, today, attached), attached)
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
