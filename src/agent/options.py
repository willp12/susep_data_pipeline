"""The one place that builds ClaudeAgentOptions for this repo's agents.

The weekly report and the analyst chat run the same read-only BigQuery tools,
so they get the same isolation: nothing reaches the model beyond the system
prompt we wrote and the MCP tools we registered.

* ``setting_sources=[]``: no user, project or local settings, hence no
  CLAUDE.md and no hooks. ``None`` would load all three (it is the CLI default).
* ``tools=[]`` plus ``disallowed_tools``: none of Claude Code's built-in tools.
  The default-deny gate alone is not enough, because the CLI runs some
  read-only built-ins without asking the gate.
* ``strict_mcp_config``: only our in-process server, never one configured on
  the machine or on the account.
"""

from __future__ import annotations

import atexit
import tempfile
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    CanUseToolShadowedWarning,
    ClaudeAgentOptions,
    HookCallback,
    HookMatcher,
)
from claude_agent_sdk.types import SystemPromptFile

from src.agent.providers import provider_env
from src.agent.sdk_tools import ALLOWED_TOOLS, SERVER_NAME, tool_gate
from src.config import Settings

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Built-ins the CLI still loads with tools=[] (features of the subscription
# account). The gate would deny them; removing them keeps the context clean.
ALWAYS_ON_TOOLS = ("Monitor", "PushNotification", "RemoteTrigger")

# Subscription accounts get a 1-hour prompt cache, whose writes cost twice the
# input price. An unattended run never sits idle that long: 5 minutes (1.25x)
# is enough.
UNATTENDED_ENV = {"FORCE_PROMPT_CACHING_5M": "1"}

# allowed_tools pre-approves our own tools, so the gate only sees everything
# else. That is the intent here, not the slip the SDK warns about.
warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)


def _in_a_file(prompt: str) -> SystemPromptFile:
    """Hand the prompt over in a file: with the glossary and the history it no
    longer fits in a command line on Windows, which stops at 32,767 characters."""
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", prefix="prompt-", suffix=".md", delete=False
    ) as file:
        file.write(prompt)
    atexit.register(Path(file.name).unlink, missing_ok=True)
    return {"type": "file", "path": file.name}


def build_agent_options(
    settings: Settings,
    *,
    system_prompt: str,
    server: Any,
    max_turns: int,
    max_budget_usd: float,
    unattended: bool = False,
    allowed_tools: Sequence[str] = ALLOWED_TOOLS,
    before_stopping: HookCallback | None = None,
) -> ClaudeAgentOptions:
    """Isolated, read-only options for one agent session.

    ``allowed_tools`` are the full names of the tools in ``server``.
    ``before_stopping`` runs when the model ends its turn, and can send it back.

    ``unattended`` is for runs nobody is waiting on (the report): they use
    ``AGENT_EFFORT`` and the short prompt cache. The chat keeps the model's
    default effort and the long cache, since a person pauses between questions.

    Effort and the USD cap apply to the Anthropic provider only: a local model
    reports no cost, and LM Studio has no notion of effort levels.
    """
    anthropic = settings.agent_provider == "anthropic"
    return ClaudeAgentOptions(
        model=settings.agent_model,
        effort=settings.agent_effort if anthropic and unattended else None,
        system_prompt=_in_a_file(system_prompt),
        mcp_servers={SERVER_NAME: server},
        strict_mcp_config=True,
        tools=[],
        disallowed_tools=list(ALWAYS_ON_TOOLS),
        allowed_tools=list(allowed_tools),
        can_use_tool=tool_gate(allowed_tools),
        permission_mode="default",
        max_turns=max_turns,
        max_budget_usd=max_budget_usd if anthropic else None,
        env={**provider_env(settings), **(UNATTENDED_ENV if unattended else {})},
        cwd=str(_REPO_ROOT),
        setting_sources=[],
        hooks={"Stop": [HookMatcher(hooks=[before_stopping])]} if before_stopping else None,
    )
