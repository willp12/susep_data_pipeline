"""run_agent end to end, with the model, BigQuery, the bucket and the e-mail faked out.

The fake model calls the real tools, so what gets published went through them.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultError,
    ResultMessage,
    TextBlock,
)

import src.agent.main as m
import src.agent.report as report
import src.agent.sdk_tools as sdk_tools
import src.agent.story_tools as story_tools
from src.config import Settings
from src.deck.render import RenderError
from src.story.corrections import load_batches
from tests.agent._fakes import FakeStore
from tests.story._data import COVERAGE, RESULTS, chart_slide, closing, slide

Tools = dict[str, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]]
Agent = Callable[[Tools], Awaitable[None]]


async def _queries(tools: Tools) -> None:
    for number in (1, 2, 3, 4):
        await tools["run_sql"]({"sql": f"SELECT {number}", "purpose": f"query {number}"})


async def _slides(tools: Tools) -> None:
    chart = {"kind": "waterfall", "query": 3, "names": "linha", "value": "var", "format": "+bi1"}
    second = chart_slide(
        chart,
        "R$ bilhões, 12 meses",
        section="Mercado",
        title="O VGBL tirou {q3[VGBL].var:abs bi1} do mercado",
    )
    for position, raw in enumerate([slide(), second], start=1):
        answer = await tools["submit_slide"]({"position": position, "slide": raw})
        assert "is_error" not in answer, answer


async def _whole_deck(tools: Tools) -> None:
    await _queries(tools)
    await _slides(tools)
    answer = await tools["close_deck"]({"closing": closing()})
    assert "is_error" not in answer, answer


class Harness:
    def __init__(self) -> None:
        self.store = FakeStore()
        self.emails: list[dict[str, Any]] = []
        self.options: ClaudeAgentOptions | None = None
        self.agent: Agent = _whole_deck
        self.failure: Exception | None = None
        self.tools: Tools = {}

    async def query(self, *, prompt: Any, options: Any) -> AsyncIterator[Any]:
        self.options = options
        yield AssistantMessage(content=[TextBlock(text="começando")], model="claude-opus-5-6")
        await self.agent(self.tools)
        yield ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=self.failure is not None,
            num_turns=9,
            session_id="s",
            total_cost_usd=0.5,
        )
        if self.failure:
            raise self.failure


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Harness:
    harness = Harness()

    def fake_run_sql(sql: str) -> dict[str, Any]:
        rows = [dict(row) for row in RESULTS[int(sql.split()[-1])].rows]
        usage = {"bytes_estimated": 1, "bytes_processed": 1, "cache_hit": False, "job_id": "j"}
        return {"rows": rows, "row_count": len(rows), **usage}

    def fake_server(name: str, version: str, tools: list[Any]) -> object:
        harness.tools = {tool.name: tool.handler for tool in tools}
        return object()

    def fake_pdf(pptx: Path) -> Path:
        pdf = pptx.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF")
        return pdf

    settings = Settings(
        anthropic_api_key="k",
        gcp_project_id="p",
        agent_model="claude-opus-5-6",
        agent_max_budget_usd=3.0,
    )
    monkeypatch.setattr(sdk_tools, "run_sql", fake_run_sql)
    monkeypatch.setattr(sdk_tools, "create_sdk_mcp_server", fake_server)
    monkeypatch.setattr(report, "to_pdf", fake_pdf)
    monkeypatch.setattr(m, "get_settings", lambda: settings)
    monkeypatch.setattr(m, "ReportStore", lambda: harness.store)
    monkeypatch.setattr(m, "read_coverage", lambda: COVERAGE)
    monkeypatch.setattr(m, "query", harness.query)
    monkeypatch.setattr(m, "_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(m, "send_report", lambda **email: harness.emails.append(email) or "sent")
    return harness


def _run(**arguments: Any) -> dict[str, Any]:
    return asyncio.run(m.run_agent(edition="curta", **arguments))


def test_an_edition_is_published_and_emailed(harness: Harness) -> None:
    result = _run()

    (entry,) = harness.store.load_manifest()["reports"]
    stem = entry["stem"]
    assert entry["edition"] == "curta"
    assert entry["period"] == "2026-10"
    assert entry["loaded_on"] == "2026-12-15"
    assert entry["model"] == "claude-opus-5-6"
    assert entry["cost_usd"] == 0.5
    assert [title.split(" ")[0:3] for title in entry["titles"]] == [
        ["A", "sinistralidade", "de"],
        ["O", "VGBL", "tirou"],
    ]
    assert entry["questions"] == ["Quanto da alta é preço?", "O VGBL volta a crescer?"]
    assert set(harness.store.objects) == {
        "manifest.json",
        f"decks/{stem[:4]}/{stem}.pptx",
        f"decks/{stem[:4]}/{stem}.pdf",
        f"decks/{stem[:4]}/{stem}.json",
        f"reports/{stem[:4]}/{stem}.md",
        f"queries/{stem[:4]}/{stem}.sql.md",
        f"logs/{stem[:4]}/{stem}.jsonl",
    }

    (email,) = harness.emails
    assert [file.name for file in email["files"]] == [
        f"{stem}.pdf",
        f"{stem}.pptx",
        f"{stem}.sql.md",
    ]
    assert "O mercado parou de crescer" in email["body"]
    assert result["email_status"] == "sent"


def test_the_text_and_the_data_match_the_deck(harness: Harness) -> None:
    _run()
    objects = harness.store.objects
    (entry,) = harness.store.load_manifest()["reports"]
    text = harness.store.download_text(entry["report_path"])
    assert text.startswith("---\ndate: ")
    assert "edition: curta" in text
    assert "| 3T26 | 51,5% |" in text
    record = json.loads(objects[entry["deck_path"]])
    assert [query["purpose"] for query in record["queries"]] == ["query 1", "query 2", "query 3"]
    assert "## Query 2: query 2" in harness.store.download_text(entry["queries_path"])


def test_the_session_is_limited_to_the_edition(harness: Harness) -> None:
    _run()
    assert harness.options is not None
    assert harness.options.effort == "high"
    assert harness.options.max_budget_usd == 1.5  # half the cap, for a short edition
    assert harness.options.allowed_tools == story_tools.STORY_TOOLS
    given = harness.options.system_prompt
    assert isinstance(given, dict)
    prompt = Path(given["path"]).read_text(encoding="utf-8")
    assert "This edition takes 2 to 3 slides" in prompt


def test_pending_corrections_go_out_once(harness: Harness) -> None:
    batches = [batch.id for batch in load_batches()]
    _run()
    _run()
    first, second = harness.store.load_manifest()["reports"]
    assert first["corrections"] == batches
    assert second["corrections"] == []
    assert "Caixa, VGBL" in harness.store.download_text(first["report_path"])
    assert "Caixa, VGBL" not in harness.store.download_text(second["report_path"])


def test_dry_run_only_writes_local_files(harness: Harness, tmp_path: Path) -> None:
    result = _run(dry_run=True)
    assert harness.store.objects == {}
    assert harness.emails == []
    names = {Path(file).suffix for file in result["files"]}
    assert names == {".md", ".json", ".jsonl", ".pptx", ".pdf"}
    assert all(Path(file).parent == tmp_path / "dry-run" for file in result["files"])


def test_nothing_goes_out_twice_on_the_same_day(harness: Harness) -> None:
    today = datetime.now(UTC).date().isoformat()
    entry = {"stem": today, "date": today, "edition": "completa", "period": "2026-10"}
    harness.store.save_manifest({"reports": [entry]})
    result = asyncio.run(m.run_agent())
    assert "skipped" in result
    assert harness.options is None  # the model wasn't even called


def test_a_session_cut_by_the_budget_publishes_what_passed(harness: Harness) -> None:
    async def out_of_budget(tools: Tools) -> None:
        await _queries(tools)
        await _slides(tools)

    harness.agent = out_of_budget
    harness.failure = ResultError("Reached maximum budget ($1.5)", data={}, exit_code=1)
    _run()
    (entry,) = harness.store.load_manifest()["reports"]
    assert len(entry["titles"]) == 2
    assert entry["questions"] == []
    assert "O que esta edição mostra" in harness.store.download_text(entry["report_path"])


def test_a_session_cut_too_early_publishes_nothing(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    harness.agent = _queries
    harness.failure = ResultError("Reached maximum budget ($1.5)", data={}, exit_code=1)
    assert m.main(["--edition", "curta"]) == 1
    assert "maximum budget" in capsys.readouterr().err
    assert harness.store.objects == {}
    assert harness.emails == []


def test_an_agent_that_gives_up_publishes_nothing(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    harness.agent = _queries
    assert m.main(["--edition", "curta"]) == 1
    assert "0 accepted; this edition takes 2 to 3" in capsys.readouterr().err
    assert harness.store.objects == {}


def test_a_missing_pdf_does_not_stop_the_edition(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_pdf(pptx: Path) -> Path:
        raise RenderError("LibreOffice not found")

    monkeypatch.setattr(report, "to_pdf", no_pdf)
    _run()
    (entry,) = harness.store.load_manifest()["reports"]
    assert entry["pdf_path"] is None
    assert entry["pptx_path"] in harness.store.objects
    assert [file.suffix for file in harness.emails[0]["files"]] == [".pptx", ".md"]


def test_main_passes_its_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[bool, str | None]] = []

    async def fake_run(*, dry_run: bool, edition: str | None) -> dict[str, Any]:
        seen.append((dry_run, edition))
        return {}

    monkeypatch.setattr(m, "run_agent", fake_run)
    assert m.main([]) == 0
    assert m.main(["--dry-run", "--edition", "completa"]) == 0
    assert seen == [(False, None), (True, "completa")]
