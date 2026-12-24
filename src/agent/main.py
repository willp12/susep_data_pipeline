"""Entrypoint for the SUSEP insights agent.

Wires the BQ tools into a Claude Agent SDK run, drives one report-generation
pass, and publishes the artifacts (analysis, SQL appendix, run log) to the GCS
reports bucket — the source of truth. Local copies under `reports/` are scratch
only (salvage if the upload fails).

Run locally (needs an agent provider in .env: ANTHROPIC_API_KEY,
CLAUDE_CODE_OAUTH_TOKEN or AGENT_PROVIDER=local; the Agent SDK ships its own
Claude Code CLI, so nothing else has to be installed):

    uv run python -m src.agent.main             # publishes and e-mails
    uv run python -m src.agent.main --dry-run   # only writes reports/dry-run/

Guardrails: an isolated session with a default-deny tool gate (see
``options``), a turn cap and a USD budget cap (both from config), on top of the
per-query byte cap already enforced in run_sql.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query

from src.agent.emailer import send_report
from src.agent.glossary import build_glossary
from src.agent.history import build_history_digest, next_mode
from src.agent.options import build_agent_options
from src.agent.proforma import render_portfolio_notes
from src.agent.providers import require_provider_credentials
from src.agent.publisher import ReportStore, publish_run, queries_path, reserve_stem
from src.agent.queries import render_queries_appendix, write_queries_appendix
from src.agent.report import extract_body, render_report, write_local_copy
from src.agent.runlog import collector, get_run_log_lines
from src.agent.sdk_tools import build_bq_server, get_query_log
from src.config import get_settings

log = structlog.get_logger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system.md"
_DRY_RUN_DIR = _REPO_ROOT / "reports" / "dry-run"

_USER_PROMPT = (
    "Gere o relatório de insights de hoje sobre os dados SUSEP SES. "
    "Siga o processo e respeite o contrato de saída definidos no system prompt."
)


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


_MODE_INSTRUCTIONS = {
    "deep-dive": (
        "Modo deste run: **deep-dive**. Escolha um fio do histórico abaixo com "
        "pergunta em aberto, chame `read_report(date)` PRIMEIRO para recuperar "
        "os números e o SQL exatos daquele report, e aprofunde com queries "
        "NOVAS (quebra mais fina, o driver por trás, série mais longa, "
        "entidades/ramos afetados)."
    ),
    "novo ângulo": (
        "Modo deste run: **novo ângulo**. Investigue algo que o histórico abaixo ainda não cobriu."
    ),
}


def _build_system_prompt(store: ReportStore) -> str:
    base = _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    glossary = build_glossary()
    history = build_history_digest(store=store)
    mode = next_mode(store.load_manifest())
    return (
        f"{base}\n\n"
        f"## Glossário (dbt docs)\n\n{glossary}\n\n"
        f"## Fusões e migrações de carteira\n\n{render_portfolio_notes()}\n\n"
        f"## Modo deste run (definido pelo pipeline)\n\n{_MODE_INSTRUCTIONS[mode]}\n\n"
        f"## Histórico de reports (o que já foi coberto)\n\n{history}\n"
    )


async def run_agent(*, dry_run: bool = False) -> dict[str, Any]:
    """Drive one agent pass and write the report. Returns run metadata.

    With ``dry_run`` the run still reads the bucket (history, mode) but stops
    after the local copies: nothing is published and no e-mail goes out.
    """
    settings = get_settings()
    require_provider_credentials(settings)
    if not settings.gcp_project_id:
        raise RuntimeError("GCP_PROJECT_ID not set — populate .env.")

    report_date = datetime.now(UTC).date()
    store = ReportStore()

    options = build_agent_options(
        settings,
        system_prompt=_build_system_prompt(store),
        server=build_bq_server(),
        max_turns=settings.agent_max_turns,
        max_budget_usd=settings.agent_max_budget_usd,
        unattended=True,
    )

    text_parts: list[str] = []
    cost_usd: float | None = None
    model_used = settings.agent_model

    log.info(
        "agent.run.start",
        model=settings.agent_model,
        effort=options.effort,
        provider=settings.agent_provider,
        dry_run=dry_run,
    )
    async for message in query(prompt=_prompt_stream(), options=options):
        if isinstance(message, AssistantMessage):
            model_used = message.model or model_used
            for block in message.content:
                if isinstance(block, TextBlock):
                    text_parts.append(block.text)
        elif isinstance(message, ResultMessage):
            cost_usd = message.total_cost_usd
            log.info(
                "agent.run.result",
                cost_usd=cost_usd,
                num_turns=message.num_turns,
                is_error=message.is_error,
            )

    body = extract_body("\n".join(text_parts))

    # Analysis and SQL are separated: the body carries only the analysis
    # (citing queries by number) and the appendix is built deterministically
    # from the run_sql log — never from model output. The stem is reserved
    # against the GCS manifest (the local fs is ephemeral in CI).
    query_log = get_query_log()
    stem = reserve_stem(report_date, store.load_manifest())
    queries_file = queries_path(stem) if query_log else None

    rendered = render_report(
        report_date=report_date,
        model=model_used,
        body=body,
        queries_run=len(query_log),
        cost_usd=cost_usd,
        ingestion_date_covered=None,
        queries_file=queries_file,
    )
    queries_text = render_queries_appendix(stem, query_log) if query_log else None

    # Local scratch copies first, so a failed upload never loses the run.
    local_dir = _DRY_RUN_DIR if dry_run else None
    local_path = write_local_copy(rendered, stem, reports_dir=local_dir)
    if queries_text:
        write_queries_appendix(queries_text, stem, reports_dir=local_dir)

    if dry_run:
        return {
            "dry_run": True,
            "local_path": str(local_path),
            "queries_run": len(query_log),
            "cost_usd": cost_usd,
            "model": model_used,
        }

    entry = publish_run(
        store,
        stem=stem,
        report_date=report_date,
        report_text=rendered,
        body=body,
        queries_text=queries_text,
        log_lines=get_run_log_lines() or None,
        model=model_used,
        cost_usd=cost_usd,
        queries_run=len(query_log),
    )

    log.info(
        "agent.run.report_published",
        bucket=store.bucket_name,
        report_path=entry["report_path"],
        local_path=str(local_path),
        queries_run=len(query_log),
    )

    # Best-effort by design: the report is already published, so a failed or
    # unconfigured send must not fail the run.
    email_status = send_report(
        stem=stem,
        body=body,
        report_text=rendered,
        queries_text=queries_text,
    )

    return {
        "bucket": store.bucket_name,
        "report_path": entry["report_path"],
        "queries_path": entry["queries_path"],
        "log_path": entry["log_path"],
        "local_path": str(local_path),
        "email_status": email_status,
        "queries_run": len(query_log),
        "cost_usd": cost_usd,
        "model": model_used,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera o report de insights da SUSEP.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="gera só as cópias locais em reports/dry-run/: não publica nem envia e-mail",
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
        result = asyncio.run(run_agent(dry_run=args.dry_run))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("---")
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
