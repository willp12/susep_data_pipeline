"""Test doubles for the agent modules."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKError,
    ResultMessage,
    TextBlock,
)

from src.agent.publisher import ReportStore
from src.agent.sdk_tools import SERVER_NAME

Tools = dict[str, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]]
Turn = Callable[[Tools, str], Awaitable[None]]


class FakeStore(ReportStore):
    """In-memory ReportStore: overrides the blob I/O, inherits manifest logic."""

    def __init__(self) -> None:
        self.bucket_name = "fake-bucket"
        self.objects: dict[str, str | bytes] = {}

    def exists(self, path: str) -> bool:
        return path in self.objects

    def download_text(self, path: str) -> str:
        stored = self.objects[path]
        return stored if isinstance(stored, str) else stored.decode("utf-8")

    def upload(self, path: str, content: bytes, content_type: str) -> None:
        self.objects[path] = content


class Script:
    """What a fake model does: one function per message, with its tools and the text.

    After the last one it only answers.
    """

    def __init__(self, *turns: Turn, cost_usd: float) -> None:
        self.turns = list(turns)
        self.cost_usd = cost_usd  # of each turn
        self.answer = "pronto"
        self.fails_at: int | None = None  # the turn that ends out of budget
        self.broken = False  # its CLI doesn't start
        self.heard: list[Any] = []  # content of each message
        self.options: ClaudeAgentOptions | None = None

    def text(self, turn: int) -> str:
        """The message it got, without the images."""
        content = self.heard[turn - 1]
        if isinstance(content, str):
            return content
        return "\n\n".join(block["text"] for block in content if block["type"] == "text")


class FakeServer:
    """Stands in for the in-process MCP server, so a fake model can reach the tools."""

    def __init__(self, name: str, version: str, tools: list[Any]) -> None:
        self.tools: Tools = {tool.name: tool.handler for tool in tools}


class FakeClient:
    """A ClaudeSDKClient that plays a script, found by a tool that only that model has."""

    def __init__(self, options: ClaudeAgentOptions, scripts: Mapping[str, Script]) -> None:
        servers: Any = options.mcp_servers
        self.tools: Tools = servers[SERVER_NAME].tools
        self.script = next(s for name, s in scripts.items() if name in self.tools)
        self.script.options = options

    async def connect(self) -> None:
        if self.script.broken:
            raise ClaudeSDKError("the CLI didn't start")

    async def disconnect(self) -> None: ...

    async def query(self, prompt: AsyncIterator[dict[str, Any]]) -> None:
        async for message in prompt:
            self.script.heard.append(message["message"]["content"])

    async def receive_response(self) -> AsyncIterator[Any]:
        script, turn = self.script, len(self.script.heard)
        if turn <= len(script.turns):
            await script.turns[turn - 1](self.tools, script.text(turn))
        yield AssistantMessage(content=[TextBlock(text=script.answer)], model="claude-opus-5-6")
        failed = turn == script.fails_at
        yield ResultMessage(
            subtype="error_max_budget_usd" if failed else "success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=failed,
            num_turns=9,
            session_id="s",
            total_cost_usd=script.cost_usd * turn,
        )
