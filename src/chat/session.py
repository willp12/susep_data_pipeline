"""Multi-turn analyst chat over the published reports and BigQuery.

Wraps ``ClaudeSDKClient`` (the Agent SDK's interactive client — unlike the
one-shot ``query()`` the weekly agent uses, it keeps the session alive across
questions, so follow-ups see the whole conversation and prior tool results).
Reuses the agent's stack wholesale: the BQ/read_report tools and default-deny
gate from ``sdk_tools``, the manifest history digest, the dbt glossary and the
anthropic/local provider toggle.

The UI layer (CLI and Streamlit) consumes ``ask()`` as a stream of
``ChatEvent``s: assistant text, tool-call notices, and the per-question result
(cost). Keeping this module UI-agnostic is what lets the interface change
without touching the agent wiring.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from src.agent.glossary import build_glossary
from src.agent.history import build_history_digest, coverage_map
from src.agent.options import build_agent_options
from src.agent.proforma import render_portfolio_notes
from src.agent.providers import require_provider_credentials
from src.agent.publisher import ReportStore
from src.agent.sdk_tools import build_bq_server
from src.config import Settings, get_settings
from src.story.corrections import render_corrections

log = structlog.get_logger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "chat.md"


@dataclass
class ChatEvent:
    """One streamed unit of the assistant's answer.

    kind 'text'   — a chunk of assistant prose (``text``).
    kind 'tool'   — a tool call notice (``text`` is a short human label).
    kind 'result' — end of the answer; ``data`` carries cost/turn metadata.
    """

    kind: str
    text: str = ""
    data: dict[str, Any] | None = None


def _tool_label(block: ToolUseBlock) -> str:
    """Short human-readable label for a tool call, for UI display."""
    name = block.name.rsplit("__", 1)[-1]
    args = block.input or {}
    if name == "run_sql":
        sql = " ".join(str(args.get("sql", "")).split())
        return f"run_sql: {sql[:120]}{'…' if len(sql) > 120 else ''}"
    if name == "read_report":
        return f"read_report: {args.get('date', '?')}"
    if name == "search_reports":
        return f"search_reports: {args.get('about', '?')}"
    if name in {"describe_table", "sample_rows"}:
        return f"{name}: {args.get('dataset', '?')}.{args.get('table', '?')}"
    return name


def events_from_message(message: Any) -> list[ChatEvent]:
    """Translate one SDK message into UI events (pure, unit-testable)."""
    events: list[ChatEvent] = []
    if isinstance(message, AssistantMessage):
        for block in message.content:
            if isinstance(block, TextBlock) and block.text.strip():
                events.append(ChatEvent(kind="text", text=block.text))
            elif isinstance(block, ToolUseBlock):
                events.append(ChatEvent(kind="tool", text=_tool_label(block)))
    elif isinstance(message, ResultMessage):
        events.append(
            ChatEvent(
                kind="result",
                data={
                    "cost_usd": message.total_cost_usd,
                    "num_turns": message.num_turns,
                    "is_error": message.is_error,
                },
            )
        )
    return events


def build_chat_system_prompt(store: ReportStore) -> str:
    base = _PROMPT_PATH.read_text(encoding="utf-8")
    glossary = build_glossary()
    manifest = store.load_manifest()
    return (
        f"{base}\n\n"
        f"## Glossário (dbt docs)\n\n{glossary}\n\n"
        f"## Fusões e migrações de carteira\n\n{render_portfolio_notes()}\n\n"
        f"## Correções de edições anteriores\n\n{render_corrections(manifest)}\n\n"
        f"## Histórico de reports: os últimos\n\n{build_history_digest(manifest)}\n\n"
        f"## Histórico de reports: o que já foi coberto\n\n{coverage_map(manifest)}\n"
    )


class ChatSession:
    """One interactive conversation. Use as an async context manager."""

    def __init__(
        self,
        *,
        store: ReportStore | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        require_provider_credentials(self._settings)
        store = store or ReportStore()

        # The USD cap covers the WHOLE conversation, not one question.
        options = build_agent_options(
            self._settings,
            system_prompt=build_chat_system_prompt(store),
            server=build_bq_server(),
            max_turns=self._settings.chat_max_turns,
            max_budget_usd=self._settings.chat_max_budget_usd,
        )
        self._client = ClaudeSDKClient(options)
        self.total_cost_usd = 0.0
        self.provider = self._settings.agent_provider
        self.model = self._settings.agent_model

    async def __aenter__(self) -> ChatSession:
        await self._client.connect()
        log.info("chat.session.start", model=self.model, provider=self.provider)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.disconnect()
        log.info("chat.session.end", total_cost_usd=self.total_cost_usd)

    async def ask(self, prompt: str) -> AsyncIterator[ChatEvent]:
        """Send one user question; yield events until the answer completes."""
        await self._client.query(prompt)
        async for message in self._client.receive_response():
            for event in events_from_message(message):
                if event.kind == "result" and event.data and event.data.get("cost_usd"):
                    # The CLI reports total_cost_usd cumulatively for the
                    # session, so this is an assignment, not an accumulation.
                    self.total_cost_usd = float(event.data["cost_usd"])
                    event.data["total_cost_usd"] = self.total_cost_usd
                yield event
