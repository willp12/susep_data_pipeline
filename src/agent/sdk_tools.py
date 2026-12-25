"""Expose the read-only BQ functions as in-process Claude Agent SDK tools.

The plain functions live in ``src.agent.tools`` (fully unit-tested). Here
we wrap each as an ``@tool`` and bundle them into an SDK MCP server. Keeping the
wrapping this thin means the SDK layer has almost no logic to test — the cost
guardrails and serialisation already live (and are tested) underneath.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Annotated, Any

from claude_agent_sdk import (
    CanUseTool,
    PermissionResultAllow,
    PermissionResultDeny,
    SdkMcpTool,
    ToolPermissionContext,
    create_sdk_mcp_server,
    tool,
)

from src.agent.history import read_report, search_reports
from src.agent.tools import describe_table, run_sql, sample_rows, search_news
from src.agent.tools.bq_query import NonReadOnlyQueryError, QueryTooExpensiveError
from src.config import get_settings

SERVER_NAME = "bq"


@dataclass
class QueryLogEntry:
    """One run_sql call, as captured for the report's SQL appendix."""

    query_no: int
    sql: str
    status: str  # 'ok' | 'rejected' | 'error'
    bytes_processed: int | None = None
    row_count: int | None = None
    cache_hit: bool | None = None
    error: str | None = None
    purpose: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)


# Run-scoped registry of every run_sql call. The agent process drives exactly
# one run, and build_bq_server (called once per run) resets it.
_QUERY_LOG: list[QueryLogEntry] = []


def get_query_log() -> list[QueryLogEntry]:
    return list(_QUERY_LOG)


def reset_query_log() -> None:
    _QUERY_LOG.clear()


def run_logged(sql: str, purpose: str = "") -> dict[str, Any]:
    """Run one query and record it, whether it works or not.

    Raises with a message meant for the model.
    """
    entry = QueryLogEntry(len(_QUERY_LOG) + 1, sql, "error", purpose=purpose)
    _QUERY_LOG.append(entry)
    try:
        result = run_sql(sql)
    except (QueryTooExpensiveError, NonReadOnlyQueryError) as exc:
        entry.status = "rejected"
        entry.error = str(exc)
        raise
    except Exception as exc:
        entry.error = f"run_sql failed: {exc}"
        raise RuntimeError(entry.error) from exc
    entry.status = "ok"
    entry.rows = result["rows"]
    entry.bytes_processed = result["bytes_processed"]
    entry.row_count = result["row_count"]
    entry.cache_hit = result["cache_hit"]
    return {"query_no": entry.query_no, **result}


@dataclass
class SearchLogEntry:
    """One search_news call, captured for the run log / sources appendix."""

    search_no: int
    query: str
    status: str  # 'ok' | 'rejected' | 'error'
    results: list[dict[str, Any]] | None = None
    error: str | None = None


# Run-scoped, reset alongside the query log in build_bq_server.
_SEARCH_LOG: list[SearchLogEntry] = []


def get_search_log() -> list[SearchLogEntry]:
    return list(_SEARCH_LOG)


def reset_search_log() -> None:
    _SEARCH_LOG.clear()


def tool_result(payload: Any) -> dict[str, Any]:
    """Text as it is, anything else as JSON."""
    if not isinstance(payload, str):
        payload = json.dumps(payload, default=str, ensure_ascii=False)
    return {"content": [{"type": "text", "text": payload}]}


def tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "is_error": True}


@tool(
    "describe_table",
    "Schema + metadata of a BigQuery table (no query, no cost). "
    "Use it to discover columns, types and row counts.",
    {
        "dataset": Annotated[str, "Dataset, e.g. susep_ses_staging"],
        "table": Annotated[str, "Table name, e.g. stg_ses_seguros"],
    },
)
async def describe_table_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_result(describe_table(args["dataset"], args["table"]))
    except Exception as exc:
        return tool_error(f"describe_table failed: {exc}")


@tool(
    "sample_rows",
    "Up to N sample rows from a table (free, uses tabledata.list, no scan). 1 <= n <= 100.",
    {
        "dataset": Annotated[str, "Dataset"],
        "table": Annotated[str, "Table name"],
        "n": Annotated[int, "Number of rows, 1-100"],
    },
)
async def sample_rows_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_result(sample_rows(args["dataset"], args["table"], int(args.get("n", 5))))
    except Exception as exc:
        return tool_error(f"sample_rows failed: {exc}")


@tool(
    "run_sql",
    "Run read-only BigQuery Standard SQL. A mandatory dry-run rejects queries over "
    "the byte cap (~1 GiB) — always filter by the latest _ingestion_date and select "
    "only the columns you need. Returns rows + bytes processed + a `query_no` you "
    "must use to cite this query in the report.",
    {"sql": Annotated[str, "BigQuery Standard SQL query"]},
)
async def run_sql_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_result(run_logged(str(args["sql"])))
    except Exception as exc:
        return tool_error(str(exc))


@tool(
    "read_report",
    "Read the full markdown of a previous report by date (YYYY-MM-DD, or "
    "YYYY-MM-DD_2 for same-day reruns). MANDATORY first step of a deep-dive "
    "run: call it on the report whose thread you are deepening — it returns "
    "the prior numbers and the SQL behind them.",
    {"date": Annotated[str, "Report stem, YYYY-MM-DD or YYYY-MM-DD_n"]},
)
async def read_report_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_result({"date": args["date"], "markdown": read_report(args["date"])})
    except Exception as exc:
        return tool_error(f"read_report failed: {exc}")


@tool(
    "search_reports",
    "Titles already published on a line of business, a group or a word, in every edition, the "
    "latest first. Use it to find which report to read, and before calling a subject new.",
    {"about": Annotated[str, 'One subject: "Garantia", "Tokio Marine", "resseguro"']},
)
async def search_reports_tool(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return tool_result(search_reports(str(args["about"])))
    except Exception as exc:
        return tool_error(f"search_reports failed: {exc}")


@tool(
    "search_news",
    "Search recent Brazil-focused web news about an insurer/group/market theme "
    "(partnerships, M&A, regulation, distribution deals) via Tavily. WRITE THE "
    "QUERY IN PORTUGUESE (e.g. 'CAIXA Seguridade parceria varejo'). Returns "
    "title, source, url, published date and snippet. News is CONTEXT — market "
    "figures still come only from BigQuery, and every news mention must cite "
    "source + date + url. Searches per run are capped.",
    {
        "query": Annotated[str, "Search query IN PORTUGUESE, e.g. 'BB Seguros parceria varejo'"],
        "days_back": Annotated[int, "Recency window in days (default 90)"],
        "max_results": Annotated[int, "Results to return, 1-10 (default 5)"],
    },
)
async def search_news_tool(args: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    query = str(args["query"])
    entry = SearchLogEntry(search_no=len(_SEARCH_LOG) + 1, query=query, status="error")

    used = sum(1 for e in _SEARCH_LOG if e.status == "ok")
    if used >= settings.news_max_searches:
        entry.status = "rejected"
        entry.error = f"search cap reached ({settings.news_max_searches}/run)"
        _SEARCH_LOG.append(entry)
        return tool_error(
            f"Search cap reached ({settings.news_max_searches} per run) — work "
            "with the results you already have."
        )
    _SEARCH_LOG.append(entry)

    try:
        results = search_news(
            query,
            days_back=int(args.get("days_back", 90)),
            max_results=int(args.get("max_results", 5)),
        )
    except Exception as exc:
        entry.error = f"search_news failed: {exc}"
        return tool_error(entry.error)
    entry.status = "ok"
    entry.results = results
    remaining = settings.news_max_searches - used - 1
    return tool_result({"results": results, "searches_remaining": remaining})


def news_tools() -> list[SdkMcpTool[Any]]:
    """search_news, but only with a key: the model never sees a tool it can't use."""
    return [search_news_tool] if get_settings().tavily_api_key else []


def full_name(tool_name: str) -> str:
    """The name the CLI gives one of our tools."""
    return f"mcp__{SERVER_NAME}__{tool_name}"


# The gate allows search_news even when it isn't registered (no key): a tool
# that isn't registered doesn't exist for the model, so this is safe.
_TOOLS = [
    describe_table_tool,
    sample_rows_tool,
    run_sql_tool,
    search_reports_tool,
    read_report_tool,
]
ALLOWED_TOOLS = [full_name(t.name) for t in (*_TOOLS, search_news_tool)]


def tool_gate(allowed: Collection[str]) -> CanUseTool:
    """Default-deny: only the registered tools may run."""

    async def gate(
        tool_name: str,
        tool_input: dict[str, Any],
        context: ToolPermissionContext,
    ) -> PermissionResultAllow | PermissionResultDeny:
        if tool_name in allowed:
            return PermissionResultAllow()
        return PermissionResultDeny(
            message=f"Tool '{tool_name}' is not allowed. Use only the bq tools.",
        )

    return gate


def new_server(tools: list[SdkMcpTool[Any]]) -> Any:
    """An in-process MCP server for one agent run. Resets the query and search logs."""
    reset_query_log()
    reset_search_log()
    return create_sdk_mcp_server(name=SERVER_NAME, version="0.1.0", tools=tools)


def build_bq_server() -> Any:
    """The read-only BigQuery tools, plus the past reports and the news."""
    return new_server([*_TOOLS, *news_tools()])
