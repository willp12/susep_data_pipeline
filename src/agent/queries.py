"""Render the SQL appendix of an edition.

It is built from the run_sql log (see ``sdk_tools.QueryLogEntry``), never from
what the model says it ran. Pages cite queries by ``query_no``, the order they
ran in.
"""

from __future__ import annotations

from src.agent.sdk_tools import QueryLogEntry

_MIB = 1024**2


def _entry_caption(entry: QueryLogEntry) -> str:
    if entry.status == "ok":
        mib = (entry.bytes_processed or 0) / _MIB
        cache = ", cache hit" if entry.cache_hit else ""
        return f"_{entry.row_count} linha(s), {mib:.1f} MiB processados{cache}_"
    return f"_status: {entry.status} — {entry.error}_"


def render_queries_appendix(report_stem: str, entries: list[QueryLogEntry]) -> str:
    """Assemble the appendix markdown: every query of the run, numbered.

    Rejected/failed queries are kept (with their error) — the appendix is the
    faithful log of what the agent ran, not just what worked.
    """
    parts = [
        f"# Apêndice de queries — {report_stem}",
        "",
        f"Queries executadas pelo agente na edição `{report_stem}`, na ordem em que "
        "rodaram. As páginas citam estas queries por número.",
        "",
    ]
    for entry in entries:
        parts.extend(
            [
                f"## Query {entry.query_no}" + (f": {entry.purpose}" if entry.purpose else ""),
                "",
                _entry_caption(entry),
                "",
                "```sql",
                entry.sql.strip(),
                "```",
                "",
            ]
        )
    return "\n".join(parts)
