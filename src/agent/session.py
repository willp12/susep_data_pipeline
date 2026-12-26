"""One conversation with a model that nobody is watching."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

import structlog
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ClaudeSDKError,
    ResultMessage,
    TextBlock,
)

log = structlog.get_logger(__name__)

Content = str | Sequence[dict[str, Any]]


class AgentSession:
    """Use as an async context manager, and ``tell`` it one thing at a time."""

    def __init__(self, role: str, options: ClaudeAgentOptions) -> None:
        self.role = role
        self.model = options.model or ""
        self.cost_usd: float | None = None
        self.answer = ""  # what it said in its last turn
        self.trouble = ""  # why it won't answer again: out of budget or turns, or an error
        self._client = ClaudeSDKClient(options)

    @property
    def over(self) -> bool:
        return bool(self.trouble)

    async def __aenter__(self) -> AgentSession:
        await self._client.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._client.disconnect()

    async def tell(self, content: Content) -> None:
        """Send a message and wait until the model ends its turn.

        A session that is over stays silent: what the model did up to then may
        still be worth keeping, so that is for the caller to judge.
        """
        if self.over:
            return
        self.answer = ""
        try:
            await self._client.query(_as_stream(content))
            async for message in self._client.receive_response():
                self._note(message)
        except ClaudeSDKError as error:
            self.trouble = str(error)
        if self.over:
            log.warning("agent.session.over", role=self.role, trouble=self.trouble)

    def _note(self, message: Any) -> None:
        if isinstance(message, AssistantMessage):
            self.model = message.model or self.model
            for block in message.content:
                if isinstance(block, TextBlock):
                    self.answer = f"{self.answer}\n\n{block.text}".strip()
        elif isinstance(message, ResultMessage):
            if message.is_error:
                self.trouble = message.result or message.subtype
            self.cost_usd = message.total_cost_usd  # of the whole session so far
            log.info(
                "agent.session.turn_ended",
                role=self.role,
                cost_usd=message.total_cost_usd,
                num_turns=message.num_turns,
                subtype=message.subtype,
            )


async def _as_stream(content: Content) -> AsyncIterator[dict[str, Any]]:
    """can_use_tool needs streaming input, and images need content blocks."""
    blocks = content if isinstance(content, str) else list(content)
    yield {
        "type": "user",
        "message": {"role": "user", "content": blocks},
        "parent_tool_use_id": None,
    }
