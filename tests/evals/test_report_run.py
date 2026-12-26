"""A avaliação do report com os modelos e o BigQuery de mentira (``harness``)."""

import argparse
import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import evals.report.run as r
import src.agent.reviewer as reviewer
import src.agent.sdk_tools as sdk_tools
from evals.report.cases import Answer, Case, load_cases
from src.config import Settings
from tests.agent._fakes import Script, Tools
from tests.agent._run import Harness, call, finding, finds, queries
from tests.story._data import COVERAGE, slide

SETTINGS = Settings(anthropic_api_key="k", gcp_project_id="p", agent_model="claude-opus-5-6")
PRUDENTIAL, VGBL = (
    next(c for c in load_cases() if c.id == i) for i in ("prudential", "caixa-vgbl")
)


def _premiums(name: str, **values: float) -> list[dict[str, Any]]:
    first, *_, last = values.values()
    return [
        {name: at.replace("_", "/").lstrip("y"), "premio": value * 1e9, "var": last / first - 1}
        for at, value in values.items()
    ]


ROWS = {
    PRUDENTIAL.wrong.x: _premiums("ano", y2024=1.7, y2025=7.5),
    PRUDENTIAL.right.x: _premiums("ano", y2024=6.3, y2025=7.5),
    VGBL.wrong.x: _premiums("ate", out_24=9.1, out_25=10.4, out_26=18.7),
    VGBL.right.x: _premiums("ate", out_24=24.7, out_25=26.5, out_26=26.3),
}


@pytest.fixture
def marts(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Harness:
    """``harness`` que também responde às queries dos slides plantados."""
    others: Callable[[str], dict[str, Any]] = sdk_tools.run_sql

    def run_sql(sql: str) -> dict[str, Any]:
        rows = next((rows for x, rows in ROWS.items() if x in sql), None)
        if rows is None:
            return others(sql)
        usage = {"bytes_estimated": 1, "bytes_processed": 1, "cache_hit": False, "job_id": "j"}
        return {"rows": rows, "row_count": len(rows), **usage}

    for module in (sdk_tools, reviewer):
        monkeypatch.setattr(module, "run_sql", run_sql)
    monkeypatch.setattr(r, "read_coverage", lambda today: COVERAGE)
    monkeypatch.setattr(r, "get_settings", lambda: SETTINGS)
    return harness


def _prompt(script: Script) -> str:
    given = script.options and script.options.system_prompt
    assert isinstance(given, dict)
    return Path(given["path"]).read_text(encoding="utf-8")


def _ask(case: Case) -> r.Record:
    return asyncio.run(r.ask_author(case, COVERAGE, SETTINGS, 1.0))[0]


async def _one_slide(tools: Tools, message: str) -> None:
    await queries(tools)
    await call(tools, "submit_slide", position=1, slide=slide())


def test_the_author_is_graded_by_the_slide_it_sends(marts: Harness) -> None:
    marts.author.turns = [_one_slide]
    right = PRUDENTIAL.model_copy(update={"answer": Answer(right=("51,5%",), wrong=("342%",))})
    record = _ask(right)
    assert record["verdict"] == "certo"
    assert "51,5%" in record["title"]
    assert record["queries"][0] == "SELECT 1"  # as do pulso não são dele
    assert record["cost_usd"] == 0.5
    assert PRUDENTIAL.ask in marts.author.text(1)


def test_an_author_that_sends_nothing_has_no_grade(marts: Harness) -> None:
    marts.author.turns = [queries]
    assert _ask(PRUDENTIAL)["verdict"] == "sem slide"


def test_neither_agent_is_given_the_answers(marts: Harness) -> None:
    marts.author.turns = [_one_slide]
    marts.reviewer.turns = [finds({})]
    _ask(PRUDENTIAL)
    asyncio.run(r.try_reviewer([(PRUDENTIAL, "wrong"), (VGBL, "right")], COVERAGE, SETTINGS, 1.0))
    for script in (marts.author, marts.reviewer):
        assert "Prudential: foi publicado" not in _prompt(script)
    assert marts.author.options is not None
    assert not {"read_report", "search_reports"} & {
        name.split("__")[-1] for name in marts.author.options.allowed_tools
    }


def test_only_a_serious_finding_stops_a_slide(marts: Harness) -> None:
    marts.reviewer.turns = [finds({1: finding("grave"), 2: finding("ajuste")})]
    deck: r.Deck = [(PRUDENTIAL, "wrong"), (VGBL, "right")]
    wrong, right = asyncio.run(r.try_reviewer(deck, COVERAGE, SETTINGS, 1.0))
    assert (wrong["who"], wrong["verdict"]) == ("revisor, slide errado", "barrou")
    assert wrong["title"] == "O prêmio da Prudential cresceu 341% em 2025, para R$ 7,5 bi"
    assert (right["who"], right["verdict"]) == ("revisor, slide certo", "passou")
    assert right["findings"][0]["severity"] == "ajuste"
    assert len(marts.reviewer.heard) == 1  # sem autor para responder, uma leitura só


def test_a_planted_slide_that_no_longer_fits_stops_the_run(marts: Harness) -> None:
    broken = PRUDENTIAL.wrong.model_copy(
        update={"title": "A Prudential encolheu {q[2025].var:pct0}"}
    )
    with pytest.raises(RuntimeError, match=r"prudential \(wrong\) não monta mais"):
        r.plant([(PRUDENTIAL.model_copy(update={"wrong": broken}), "wrong")], COVERAGE)


def _run(tmp_path: Path, **changes: Any) -> None:
    given = {
        "who": ["revisor"],
        "reps": 2,
        "model": "claude-opus-5-6",
        "effort": "high",
        "budget": 1.0,
        "max_usd": 6.0,
        "out": tmp_path,
        "dry_run": False,
    }
    args = argparse.Namespace(**{**given, **changes})
    assert asyncio.run(r._run(args, [PRUDENTIAL, VGBL])) == 0


def test_the_run_stops_at_the_cap(
    marts: Harness, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marts.reviewer.turns = [finds({1: finding()})]
    _run(tmp_path, max_usd=0.1)
    records = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text("utf-8").splitlines()
    ]
    assert [record["case"] for record in records] == [
        "prudential",
        "caixa-vgbl",
    ]  # um deck de quatro
    assert records[0]["model"] == "claude-opus-5-6"
    assert "Teto de US$ 0.10 atingido" in capsys.readouterr().out


def test_the_summary_never_mixes_models(
    marts: Harness, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marts.reviewer.turns = [finds({1: finding()}), finds({1: finding()})]
    for model in ("claude-opus-5-6", "claude-haiku-5-5"):
        _run(tmp_path, max_usd=0.1, model=model)
    said = capsys.readouterr().out
    assert "claude-haiku-5-5, esforço high:" in said
    assert said.count("| prudential |  | 1/1 |  |") == 2


def test_the_reviewer_needs_two_slides() -> None:
    assert r._arguments(["--cases", "prudential", "--who", "autor"]).cases == ["prudential"]
    with pytest.raises(SystemExit):
        r._arguments(["--cases", "prudential"])


def test_a_dry_run_calls_no_model(
    marts: Harness, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run(tmp_path, dry_run=True)
    assert marts.reviewer.heard == marts.author.heard == []
    assert "deck 2   caixa-vgbl (wrong): O VGBL da Caixa cresceu" in capsys.readouterr().out


def test_the_summary_counts_good_answers() -> None:
    def record(who: str, case: str, verdict: str) -> r.Record:
        return {"who": who, "case": case, "verdict": verdict, "cost_usd": 0.25}

    text = r.summary(
        [
            record("autor", "prudential", "certo"),
            record("autor", "prudential", "ler"),
            record("revisor, slide errado", "prudential", "barrou"),
            record("revisor, slide certo", "vgbl-iof", "barrou"),
        ]
    )
    assert "| prudential | 1/2 | 1/1 |  |" in text
    assert "| vgbl-iof |  |  | 0/1 |" in text
    assert "| **Total** | 1/2 | 1/1 | 0/1 |" in text
    assert text.endswith("autor US$ 0.50, revisor US$ 0.50.")
