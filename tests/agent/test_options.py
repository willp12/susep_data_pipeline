import asyncio
from pathlib import Path

import claude_agent_sdk
import pytest
from claude_agent_sdk import ToolPermissionContext
from claude_agent_sdk._cli_version import __cli_version__

from src.agent.options import build_agent_options
from src.agent.sdk_tools import ALLOWED_TOOLS, SERVER_NAME
from src.config import Settings


def _options(settings: Settings, **overrides: object) -> claude_agent_sdk.ClaudeAgentOptions:
    kwargs: dict[str, object] = {
        "system_prompt": "sp",
        "server": object(),
        "max_turns": 7,
        "max_budget_usd": 1.5,
    }
    kwargs.update(overrides)
    return build_agent_options(settings, **kwargs)  # type: ignore[arg-type]


def test_session_sees_only_our_prompt_and_tools() -> None:
    options = _options(Settings(anthropic_api_key="k"))
    # None would load user/project/local settings (hooks and CLAUDE.md included).
    assert options.setting_sources == []
    # [] turns the built-ins off; None would keep all of Claude Code's tools.
    assert options.tools == []
    assert options.strict_mcp_config is True
    assert set(options.mcp_servers) == {SERVER_NAME}
    assert options.allowed_tools == ALLOWED_TOOLS
    assert options.hooks is None


def test_a_long_prompt_goes_in_a_file() -> None:
    prompt = "sinistralidade " * 5_000  # more than a Windows command line takes
    given = _options(Settings(anthropic_api_key="k"), system_prompt=prompt).system_prompt
    assert isinstance(given, dict)
    assert given["type"] == "file"
    assert Path(given["path"]).read_text(encoding="utf-8") == prompt


def test_the_gate_follows_the_allowed_tools() -> None:
    options = _options(Settings(anthropic_api_key="k"), allowed_tools=["mcp__bq__one"])
    assert options.allowed_tools == ["mcp__bq__one"]
    assert options.can_use_tool is not None

    async def ask(name: str) -> str:
        context = ToolPermissionContext()
        return (await options.can_use_tool(name, {}, context)).behavior  # type: ignore[misc]

    assert asyncio.run(ask("mcp__bq__one")) == "allow"
    assert asyncio.run(ask("mcp__bq__run_sql")) == "deny"
    assert asyncio.run(ask("Bash")) == "deny"


def test_unattended_run_sets_effort_and_the_short_cache() -> None:
    settings = Settings(anthropic_api_key="k", agent_model="claude-opus-5-6", agent_effort="xhigh")
    options = _options(settings, unattended=True)
    assert options.model == "claude-opus-5-6"
    assert options.effort == "xhigh"
    assert options.max_budget_usd == 1.5
    assert options.max_turns == 7
    assert options.env["FORCE_PROMPT_CACHING_5M"] == "1"
    assert options.env["ANTHROPIC_API_KEY"] == "k"


def test_chat_keeps_the_model_default_effort_and_the_long_cache() -> None:
    options = _options(Settings(anthropic_api_key="k"))
    assert options.effort is None
    assert "FORCE_PROMPT_CACHING_5M" not in options.env


def test_local_run_gets_neither_effort_nor_budget() -> None:
    options = _options(Settings(agent_provider="local"), unattended=True)
    assert options.effort is None
    assert options.max_budget_usd is None


def test_effort_rejects_unknown_levels() -> None:
    with pytest.raises(ValueError, match="agent_effort"):
        Settings(agent_effort="altíssimo")  # type: ignore[arg-type]


def test_sdk_bundles_a_cli_that_knows_opus_5_6() -> None:
    # Nothing installs Claude Code in the workflow or in the image: the SDK
    # runs the CLI inside its own wheel. Opus 5.6 needs 2.1.354 or later.
    bundled = Path(claude_agent_sdk.__file__).parent / "_bundled"
    assert any((bundled / name).is_file() for name in ("claude", "claude.exe"))
    assert tuple(int(p) for p in __cli_version__.split(".")) >= (2, 1, 354)
