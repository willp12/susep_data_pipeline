"""run_agent wiring, with the model, the bucket and the e-mail faked out."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

import src.agent.main as m
from src.config import Settings
from tests.agent._fakes import FakeStore

_REPORT = "===REPORT START===\nModo: novo ângulo\n### 1. Achado\ntexto\n===REPORT END==="


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    calls: dict[str, Any] = {"store": FakeStore(), "emails": [], "options": None}

    async def fake_query(*, prompt: Any, options: Any) -> AsyncIterator[Any]:
        calls["options"] = options
        yield AssistantMessage(content=[TextBlock(text=_REPORT)], model="claude-opus-5-6")
        yield ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=1,
            session_id="s",
            total_cost_usd=0.5,
        )

    settings = Settings(anthropic_api_key="k", gcp_project_id="p", agent_model="claude-opus-5-6")
    monkeypatch.setattr(m, "get_settings", lambda: settings)
    monkeypatch.setattr(m, "ReportStore", lambda: calls["store"])
    monkeypatch.setattr(m, "build_glossary", lambda: "glossário")
    monkeypatch.setattr(m, "query", fake_query)
    monkeypatch.setattr(m, "_DRY_RUN_DIR", tmp_path / "dry-run")
    monkeypatch.setattr(
        m, "write_local_copy", _local_copy_in(m.write_local_copy, tmp_path / "reports")
    )
    monkeypatch.setattr(m, "send_report", lambda **kw: calls["emails"].append(kw) or "sent")
    return calls


def _local_copy_in(original: Any, default_dir: Path) -> Any:
    def write(text: str, stem: str, *, reports_dir: Path | None = None) -> Path:
        path: Path = original(text, stem, reports_dir=reports_dir or default_dir)
        return path

    return write


def test_run_publishes_and_emails(harness: dict[str, Any]) -> None:
    result = asyncio.run(m.run_agent())

    (entry,) = harness["store"].load_manifest()["reports"]
    assert entry["model"] == "claude-opus-5-6"
    assert entry["titles"] == ["1. Achado"]
    assert len(harness["emails"]) == 1
    assert result["email_status"] == "sent"
    assert harness["options"].effort == "high"


def test_system_prompt_carries_the_portfolio_events(harness: dict[str, Any]) -> None:
    asyncio.run(m.run_agent())
    prompt = harness["options"].system_prompt
    assert "## Fusões e migrações de carteira" in prompt
    assert "incorpora a XS2" in prompt


def test_dry_run_only_writes_local_files(harness: dict[str, Any]) -> None:
    result = asyncio.run(m.run_agent(dry_run=True))

    assert harness["store"].objects == {}
    assert harness["emails"] == []
    path = Path(result["local_path"])
    assert path.parent.name == "dry-run"
    assert "### 1. Achado" in path.read_text(encoding="utf-8")


def test_main_passes_the_dry_run_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bool] = []

    async def fake_run(*, dry_run: bool = False) -> dict[str, Any]:
        seen.append(dry_run)
        return {}

    monkeypatch.setattr(m, "run_agent", fake_run)
    assert m.main(["--dry-run"]) == 0
    assert m.main([]) == 0
    assert seen == [True, False]


def test_a_run_cut_by_the_budget_publishes_nothing(
    harness: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def capped_query(*, prompt: Any, options: Any) -> AsyncIterator[Any]:
        yield AssistantMessage(content=[TextBlock(text=_REPORT)], model="claude-opus-5-6")
        raise RuntimeError("Claude Code returned an error result: Reached maximum budget ($1.25)")

    monkeypatch.setattr(m, "query", capped_query)

    assert m.main([]) == 1
    assert "maximum budget" in capsys.readouterr().err
    assert harness["store"].objects == {}
    assert harness["emails"] == []
