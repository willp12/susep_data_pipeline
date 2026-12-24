from src.agent.queries import render_queries_appendix
from src.agent.sdk_tools import QueryLogEntry


def _ok_entry(no: int, sql: str = "SELECT 1") -> QueryLogEntry:
    return QueryLogEntry(
        query_no=no,
        sql=sql,
        status="ok",
        bytes_processed=2 * 1024**2,
        row_count=12,
        cache_hit=False,
    )


def test_render_appendix_numbers_queries_in_order() -> None:
    out = render_queries_appendix(
        "2026-06-09",
        [_ok_entry(1, "SELECT a FROM t"), _ok_entry(2, "SELECT b FROM t")],
    )
    assert "# Apêndice de queries — 2026-06-09" in out
    assert out.index("## Query 1") < out.index("## Query 2")
    assert "SELECT a FROM t" in out
    assert "12 linha(s), 2.0 MiB processados" in out


def test_render_appendix_keeps_failed_queries() -> None:
    rejected = QueryLogEntry(
        query_no=1,
        sql="SELECT * FROM huge",
        status="rejected",
        error="over the cap",
    )
    out = render_queries_appendix("2026-06-09", [rejected])
    assert "status: rejected — over the cap" in out
    assert "SELECT * FROM huge" in out


def test_render_appendix_titles_a_query_with_its_purpose() -> None:
    entry = _ok_entry(3)
    entry.purpose = "Prêmio por linha"
    assert "## Query 3: Prêmio por linha\n" in render_queries_appendix("2026-12-28", [entry])
