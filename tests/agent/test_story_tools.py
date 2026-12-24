import asyncio
import json
from typing import Any

import pytest

import src.agent.sdk_tools as sdk_tools
import src.agent.story_tools as story_tools
from src.agent.tools.bq_query import QueryTooExpensiveError
from src.story.edition import SHORT
from src.story.storyline import Storyline
from tests.story._data import COVERAGE, closing, slide


def _result(rows: list[dict[str, Any]]) -> dict[str, Any]:
    usage = {"bytes_processed": 3 * 1024**2, "cache_hit": False}
    return {"rows": rows, "row_count": len(rows), **usage}


def _call(handler: Any, **arguments: Any) -> tuple[bool, str]:
    answer = asyncio.run(handler(arguments))
    return not answer.get("is_error", False), answer["content"][0]["text"]


@pytest.fixture
def tools(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The handlers the server registers, by name."""
    registered: dict[str, Any] = {}

    def fake_server(name: str, version: str, tools: list[Any]) -> object:
        registered.update({tool.name: tool for tool in tools})
        return object()

    monkeypatch.setattr(sdk_tools, "create_sdk_mcp_server", fake_server)
    story = Storyline(SHORT, COVERAGE, story_tools.query_results)
    story_tools.build_story_server(story)
    return registered


def test_every_registered_tool_is_allowed(tools: dict[str, Any]) -> None:
    allowed = {name.removeprefix("mcp__bq__") for name in story_tools.STORY_TOOLS}
    assert set(tools) | {"search_news"} == allowed


def test_a_query_answers_with_a_table_and_keeps_its_rows(
    tools: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [{"linha": "Automóvel", "premio": 64123456789.0, "cresc": 0.08823}]
    monkeypatch.setattr(sdk_tools, "run_sql", lambda sql: _result(rows))
    accepted, text = _call(tools["run_sql"].handler, sql="SELECT 1", purpose="Prêmio por linha")
    assert accepted
    assert text == (
        "query_no 1: 1 rows, 3.0 MiB\nlinha | premio | cresc\nAutomóvel | 64123456789 | 0.08823"
    )
    result = story_tools.query_results()[1]
    assert result.purpose == "Prêmio por linha"
    assert result.rows == rows


def test_a_long_result_shows_both_ends(
    tools: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sdk_tools, "run_sql", lambda sql: _result([{"n": n} for n in range(200)]))
    _, text = _call(tools["run_sql"].handler, sql="SELECT 1", purpose="x")
    lines = text.splitlines()
    assert lines[2] == "0"
    assert lines[41:44] == [
        "39",
        "... 150 rows not shown; charts and references can still use them ...",
        "190",
    ]
    assert len(story_tools.query_results()[1].rows) == 200


def test_a_refused_query_is_not_a_source(
    tools: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def too_big(sql: str) -> dict[str, Any]:
        raise QueryTooExpensiveError(2 * 1024**3, 1024**3)

    monkeypatch.setattr(sdk_tools, "run_sql", too_big)
    accepted, _ = _call(tools["run_sql"].handler, sql="SELECT *", purpose="x")
    assert not accepted
    assert story_tools.query_results() == {}
    assert sdk_tools.get_query_log()[0].status == "rejected"


def test_a_slide_can_come_as_text(tools: dict[str, Any]) -> None:
    accepted, text = _call(tools["submit_slide"].handler, position=1, slide=json.dumps(slide()))
    assert not accepted
    assert "there is no q2; queries that worked: none yet" in text


@pytest.mark.parametrize("raw", ["not json", "[1]", [1]])
def test_something_that_is_not_a_slide_is_explained(tools: dict[str, Any], raw: Any) -> None:
    accepted, text = _call(tools["submit_slide"].handler, position=1, slide=raw)
    assert not accepted
    assert "Error" in text


def test_descriptions_fit_in_what_claude_code_shows(tools: dict[str, Any]) -> None:
    """It cuts a tool's description at 2,048 characters, without a warning."""
    assert max(len(tool.description) for tool in tools.values()) < 2048


def test_an_agent_that_stops_early_is_sent_back_twice() -> None:
    story = Storyline(SHORT, COVERAGE, dict)
    check = story_tools.finish_first(story)

    def stop() -> Any:
        return asyncio.run(check({}, None, {"signal": None}))  # type: ignore[arg-type]

    first = stop()
    assert first["decision"] == "block"
    assert "0 accepted; this edition takes 2 to 3" in first["reason"]
    assert stop()["decision"] == "block"
    assert stop() == {}  # it had its chances


def test_an_agent_that_closed_the_deck_can_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    story = Storyline(SHORT, COVERAGE, dict)
    monkeypatch.setattr(Storyline, "closed", True)
    assert asyncio.run(story_tools.finish_first(story)({}, None, {"signal": None})) == {}  # type: ignore[arg-type]
    assert closing()["questions"]
