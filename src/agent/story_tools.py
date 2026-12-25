"""Tools of the agent that writes the deck.

Same read-only BigQuery tools as the chat, except that ``run_sql`` asks what
each query is for and answers with a preview: the rows stay here, and the
slides point to them. The other four tools hand slides over to a
``Storyline``, which accepts or refuses each one on the spot.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any

from claude_agent_sdk import (
    HookCallback,
    HookContext,
    HookInput,
    HookJSONOutput,
    SdkMcpTool,
    tool,
)

from src.agent.sdk_tools import (
    describe_table_tool,
    full_name,
    get_query_log,
    new_server,
    news_tools,
    read_report_tool,
    run_logged,
    sample_rows_tool,
    search_news_tool,
    search_reports_tool,
    tool_error,
    tool_result,
)
from src.story.results import Result
from src.story.storyline import Reply, Storyline

# A long result costs context on every turn that follows, and the charts read
# the rows from here anyway.
_FIRST_ROWS = 40
_LAST_ROWS = 10

_MIB = 1024**2


def query_results() -> dict[int, Result]:
    """Queries that worked, by number, for the storyline to read values from."""
    return {
        entry.query_no: Result(entry.query_no, entry.purpose, entry.sql, entry.rows)
        for entry in get_query_log()
        if entry.status == "ok"
    }


@tool(
    "run_sql",
    "Run read-only BigQuery Standard SQL. Queries over ~1 GiB are refused before they run. "
    "Answers with a query_no and a preview; every row is kept, and slides point to the values "
    "as q<query_no>. Return raw values (reais, and ratios as fractions: 0.515 for 51.5%), put "
    "the row's name in the first column, use short column names in Portuguese and order the "
    "rows the way they should be drawn.",
    {
        "sql": Annotated[str, "BigQuery Standard SQL query"],
        "purpose": Annotated[
            str,
            "What it brings, in Portuguese, up to 60 characters; printed on the method page, "
            'e.g. "Prêmio por linha, 12 meses até out/26 e out/25"',
        ],
    },
)
async def run_sql_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run_logged(str(args["sql"]), str(args["purpose"]))
    except Exception as exc:
        return tool_error(str(exc))
    mib = (result["bytes_processed"] or 0) / _MIB
    return tool_result(f"query_no {result['query_no']}, {mib:.1f} MiB\n{preview(result['rows'])}")


def preview(rows: Sequence[Mapping[str, Any]]) -> str:
    """The rows as a compact table, without the middle of a long one."""
    lines = [f"{len(rows)} rows"]
    if not rows:
        return lines[0]
    lines.append(" | ".join(rows[0]))
    shown = [" | ".join(_short(value) for value in row.values()) for row in rows]
    if len(shown) > _FIRST_ROWS + _LAST_ROWS:
        left = len(shown) - _FIRST_ROWS - _LAST_ROWS
        middle = f"... {left} rows not shown; charts and references can still use them ..."
        shown = [*shown[:_FIRST_ROWS], middle, *shown[-_LAST_ROWS:]]
    return "\n".join([*lines, *shown])


def _short(value: Any) -> str:
    if not isinstance(value, float):
        return str(value)
    return f"{value:.0f}" if abs(value) >= 1000 else f"{value:.4g}"


def free_form(name: str, about: str, **others: Any) -> dict[str, Any]:
    """Schema with one free-form object. The storyline validates it and reports every
    problem with its place; the SDK's own check would stop at the first, without one."""
    properties = {**others, name: {"type": "object", "description": about}}
    return {"type": "object", "properties": properties, "required": list(properties)}


_POSITION = {"type": "integer", "description": "1 for the first slide after the summary"}


def _slide_tools(story: Storyline) -> list[SdkMcpTool[Any]]:
    def answer(attempt: Callable[[], Reply]) -> dict[str, Any]:
        try:
            reply = attempt()
        except Exception as exc:  # a bug here must cost a slide, never the run
            return tool_error(f"{type(exc).__name__}: {exc}")
        return tool_result(reply.text) if reply.accepted else tool_error(reply.text)

    @tool(
        "submit_slide",
        "Put a slide in the deck, or replace the one in that position. The code fills in the "
        "numbers, draws the chart, tests the claims and measures the text. It answers with the "
        "finished sentences, or with everything that has to be fixed; a slide that isn't accepted "
        'isn\'t in the deck. The fields are in "How to write a slide", in your instructions.',
        free_form("slide", "a Slide", position=_POSITION),
    )
    async def submit_slide(args: dict[str, Any]) -> dict[str, Any]:
        return answer(lambda: story.submit(int(args["position"]), parsed(args["slide"])))

    @tool(
        "fix_slide",
        "Resubmit a slide you already sent, changing only some of its top-level fields. "
        'Example: {"position": 2, "changes": {"title": "..."}}',
        free_form("changes", "fields of the Slide to replace", position=_POSITION),
    )
    async def fix_slide(args: dict[str, Any]) -> dict[str, Any]:
        return answer(lambda: story.fix(int(args["position"]), parsed(args["changes"])))

    @tool("drop_slide", "Take the slide in that position out of the deck.", {"position": int})
    async def drop_slide(args: dict[str, Any]) -> dict[str, Any]:
        return answer(lambda: story.drop(int(args["position"])))

    @tool(
        "close_deck",
        "Finish the deck with the executive summary, the cover and the questions left open. Call "
        'it once every slide is accepted. The fields are in "How to write a slide".',
        free_form("closing", "a Closing"),
    )
    async def close_deck(args: dict[str, Any]) -> dict[str, Any]:
        return answer(lambda: story.close(parsed(args["closing"])))

    return [submit_slide, fix_slide, drop_slide, close_deck]


def parsed(value: Any) -> dict[str, Any]:
    """Models sometimes send a nested object as a JSON string."""
    content = json.loads(value) if isinstance(value, str) else value
    if not isinstance(content, dict):
        raise ValueError("send an object with the fields described in your instructions")
    return content


_READ_TOOLS = [
    describe_table_tool,
    sample_rows_tool,
    run_sql_tool,
    search_reports_tool,
    read_report_tool,
]

STORY_TOOLS = [
    full_name(name)
    for name in (
        *(t.name for t in _READ_TOOLS),
        search_news_tool.name,
        "submit_slide",
        "fix_slide",
        "drop_slide",
        "close_deck",
    )
]


def build_story_server(story: Storyline) -> Any:
    return new_server([*_READ_TOOLS, *news_tools(), *_slide_tools(story)])


def stop_unless(missing: Callable[[], str | None], reminders: int = 2) -> HookCallback:
    """Stop hook: an agent that ends its turn with something ``missing`` is sent back."""
    sent = 0

    async def check(
        hook_input: HookInput, tool_use_id: str | None, context: HookContext
    ) -> HookJSONOutput:
        nonlocal sent
        reason = missing()
        if not reason or sent >= reminders:
            sent = 0  # the next turn gets its own reminders
            return {}
        sent += 1
        return {"decision": "block", "reason": reason}

    return check
