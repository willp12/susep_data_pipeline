"""run_agent end to end. ``harness`` (see conftest) fakes the models and the services."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import src.agent.main as m
import src.agent.report as report
import src.agent.story_tools as story_tools
from src.deck.render import RenderError
from src.story.corrections import load_batches
from tests.agent._fakes import Script, Tools
from tests.agent._run import Harness, call, open_deck, queries, waterfall
from tests.story._data import closing, slide


def _prompt(script: Script) -> str:
    given = script.options and script.options.system_prompt
    assert isinstance(given, dict)
    return Path(given["path"]).read_text(encoding="utf-8")


def test_an_edition_is_published_and_emailed(harness: Harness) -> None:
    result = harness.run()

    entry = harness.entry
    stem = entry["stem"]
    assert entry["edition"] == "curta"
    assert entry["period"] == "2026-10"
    assert entry["loaded_on"] == "2026-12-15"
    assert entry["model"] == "claude-opus-5-6"
    assert entry["cost_usd"] == 0.7  # writing and reviewing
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

    ((mail, attached),) = harness.emails
    assert [file.name for file in attached] == [f"{stem}.pdf", f"{stem}.pptx", f"{stem}.sql.md"]
    assert mail.subject.startswith("SUSEP out/26: O mercado parou de crescer")
    assert "- Página 5: A linha Crédito está fora do padrão" in mail.text
    assert result["email_status"] == "sent"


def test_the_text_and_the_data_match_the_deck(harness: Harness) -> None:
    harness.run()
    text = harness.text
    assert text.startswith("---\ndate: ")
    assert "edition: curta" in text
    assert "| 3T26 | 51,5% |" in text
    purposes = [query["purpose"] for query in harness.record["queries"]]
    assert [purpose.split(":")[0] for purpose in purposes[:2]] == ["Pulso", "Pulso"]
    assert purposes[2:] == ["query 1", "query 2", "query 3"]
    queries_file = harness.store.download_text(harness.entry["queries_path"])
    assert "## Query 4: query 2" in queries_file


def test_the_session_is_limited_to_the_edition(harness: Harness) -> None:
    harness.run()
    options = harness.author.options
    assert options is not None
    assert options.effort == "high"
    assert options.max_budget_usd == 1.5  # half the cap, for a short edition
    assert options.allowed_tools == story_tools.STORY_TOOLS
    assert "This edition takes 2 to 3 slides" in _prompt(harness.author)


def test_the_pulse_goes_out_in_every_edition(harness: Harness) -> None:
    harness.run()
    page = harness.text.split("### 5. ")[1].split("\n### ")[0]
    assert page.startswith("A linha Crédito está fora do padrão em out/26")
    assert "| **Crédito** | 64,3 |" in page
    assert "| 1 | Pulso: cada linha e o seu normal, até out/26 | 2 | 5 |" in harness.text


def test_the_author_starts_from_the_alerts(harness: Harness) -> None:
    harness.run()
    section = _prompt(harness.author).split("## Pulso do mercado")[1].split("\n## ")[0]
    assert "`q2`, the alerts" in section
    assert "Crédito | sinistralidade | 2.03 | 0.657" in section


def test_pending_corrections_go_out_once(harness: Harness) -> None:
    batches = [batch.id for batch in load_batches()]
    harness.run()
    assert harness.entry["corrections"] == batches
    assert "Caixa, VGBL" in harness.text

    second = Harness()
    harness.author, harness.reviewer = second.author, second.reviewer
    harness.run()
    assert harness.entry["corrections"] == []
    assert "Caixa, VGBL" not in harness.text


def test_both_agents_are_told_what_was_wrong(harness: Harness) -> None:
    found = {"edition": "2026-05-25", "said": "segundo ciclo", "shown": "O Crédito voltou"}
    harness.store.save_manifest({"reports": [{"stem": "2026-06-20", "retractions": [found]}]})
    harness.run()
    for script in (harness.author, harness.reviewer):
        assert "- Prudential: foi publicado" in _prompt(script)
        assert "- A edição 2026-05-25 publicou “segundo ciclo”" in _prompt(script)


def test_what_an_edition_corrects_is_remembered(harness: Harness) -> None:
    harness.store.save_manifest(
        {"reports": [{"stem": "2026-06-20", "report_path": "old.md", "titles": ["Danos parou"]}]}
    )
    harness.store.objects["old.md"] = "## 1. A sinistralidade de Danos **parou de subir**"
    said = {"edition": "2026-06-20", "said": "A sinistralidade de Danos parou de subir"}

    async def corrects(tools: Tools, message: str) -> None:
        await queries(tools)
        await call(tools, "submit_slide", position=1, slide=slide(corrects=[said]))
        await call(tools, "submit_slide", position=2, slide=waterfall())
        await call(tools, "close_deck", closing=closing())

    harness.author.turns = [corrects]
    harness.run()
    assert "Corrige a edição de 20/06/2026: “A sinistralidade de Danos parou" in harness.text
    title = harness.entry["titles"][0]
    assert harness.entry["retractions"] == [{**said, "shown": title}]

    second = Harness()
    harness.author, harness.reviewer = second.author, second.reviewer
    harness.run()
    assert harness.entry["retractions"] == []
    for script in (harness.author, harness.reviewer):
        assert f"A edição 2026-06-20 publicou “{said['said']}”" in _prompt(script)


def test_dry_run_only_writes_local_files(harness: Harness, tmp_path: Path) -> None:
    result = harness.run(dry_run=True)
    assert harness.store.objects == {}
    assert harness.emails == []
    names = {Path(file).suffix for file in result["files"]}
    assert names == {".md", ".json", ".jsonl", ".pptx", ".pdf"}
    assert all(Path(file).parent == tmp_path / "dry-run" for file in result["files"])
    assert "O mercado parou de crescer" in Path(result["email"]).read_text(encoding="utf-8")


def test_nothing_goes_out_twice_in_the_same_week(harness: Harness) -> None:
    today = datetime.now(UTC).date().isoformat()
    entry = {"stem": today, "date": today, "edition": "completa", "period": "2026-10"}
    harness.store.save_manifest({"reports": [entry]})
    result = harness.run(edition=None)
    assert "skipped" in result
    assert harness.author.options is None  # the model wasn't even called


def test_a_session_cut_by_the_budget_publishes_what_passed(harness: Harness) -> None:
    harness.author.turns = [open_deck]
    harness.author.fails_at = 1
    harness.run()
    assert len(harness.entry["titles"]) == 2
    assert harness.entry["questions"] == []
    assert "O que esta edição mostra" in harness.text


def test_a_session_cut_too_early_publishes_nothing(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    harness.author.turns = [queries]
    harness.author.fails_at = 1
    assert m.main(["--edition", "curta"]) == 1
    error = capsys.readouterr().err
    assert "0 accepted; this edition takes 2 to 3" in error
    assert "error_max_budget_usd" in error
    assert harness.store.objects == {}
    assert harness.emails == []


def test_an_agent_that_gives_up_publishes_nothing(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    harness.author.turns = [queries]
    harness.author.answer = "não encontrei nada"
    assert m.main(["--edition", "curta"]) == 1
    assert "não encontrei nada" in capsys.readouterr().err
    assert harness.reviewer.heard == []
    assert harness.store.objects == {}


def test_a_missing_pdf_does_not_stop_the_edition(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_pdf(pptx: Path) -> Path:
        raise RenderError("LibreOffice not found")

    monkeypatch.setattr(report, "to_pdf", no_pdf)
    harness.run()
    entry = harness.entry
    assert entry["pdf_path"] is None
    assert entry["pptx_path"] in harness.store.objects
    assert [file.suffix for file in harness.emails[0][1]] == [".pptx", ".md"]


def test_main_passes_its_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[bool, str | None]] = []

    async def fake_run(*, dry_run: bool, edition: str | None) -> dict[str, Any]:
        seen.append((dry_run, edition))
        return {}

    monkeypatch.setattr(m, "run_agent", fake_run)
    assert m.main([]) == 0
    assert m.main(["--dry-run", "--edition", "completa"]) == 0
    assert seen == [(False, None), (True, "completa")]
