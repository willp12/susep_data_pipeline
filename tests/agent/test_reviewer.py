"""The review inside a run: who hears what, and what goes out in the end."""

import base64
from pathlib import Path
from typing import Any

import pytest

import src.agent.main as m
import src.agent.reviewer as reviewer
from src.deck.render import RenderError
from tests.agent._fakes import Tools
from tests.agent._run import Harness, asked, call, finding, finds, open_deck, waterfall
from tests.story._data import closing


async def _three_slides(tools: Tools, message: str) -> None:
    await open_deck(tools)
    extra = waterfall(title="Automóvel cresceu {q3[Automóvel].cresc:pct1}")
    await call(tools, "submit_slide", position=3, slide=extra)
    await call(tools, "close_deck", closing=closing())


async def _fix_the_second(
    tools: Tools, message: str, title: str = "O VGBL encolheu {q3[VGBL].cresc:abs pct1} em 12 meses"
) -> None:
    await call(tools, "fix_slide", position=2, changes={"title": title})
    await call(tools, "close_deck", closing=closing())


async def _reword_the_second(tools: Tools, message: str) -> None:
    await _fix_the_second(tools, message, "Em 12 meses, o VGBL recuou {q3[VGBL].cresc:abs pct1}")


def test_a_good_deck_is_read_once(harness: Harness) -> None:
    harness.run()
    entry = harness.entry
    assert (entry["reviewed"], entry["review_findings"], entry["slides_dropped"]) == (True, 0, 0)
    assert len(harness.author.heard) == len(harness.reviewer.heard) == 1
    assert "leu cada página contra os dados e não apontou problemas." in harness.text


def test_the_reviewer_gets_every_page_with_its_image_and_its_queries(harness: Harness) -> None:
    harness.run()
    message = harness.reviewer.text(1)
    assert asked(message) == [0, 1, 2]
    assert "## Slide 0 (summary)" in message
    assert "| 3T26 | 51,5% |" in message
    assert "- a maior da série: `q4[last].maior`" in message
    assert "## q5: query 3\n\nSELECT 3\n\n3 rows\nlinha | premio" in message
    images = [b["source"]["data"] for b in harness.reviewer.heard[0] if b["type"] == "image"]
    # The cover is page 1, and nobody reviews it.
    assert [base64.b64decode(image) for image in images] == [b"page 2", b"page 3", b"page 4"]


def test_a_finding_goes_to_the_author_and_the_fix_comes_back(harness: Harness) -> None:
    harness.author.turns.append(_fix_the_second)
    harness.author.answer = "Troquei o título do slide 2."
    harness.reviewer.turns = [finds({2: finding()}), finds({})]
    harness.run()

    assert "### Slide 2\n- **grave, fusão**: a queda é uma fusão" in harness.author.text(2)
    again = harness.reviewer.text(2)
    assert asked(again) == [2]  # the summary was closed again, with the same words
    assert "> Troquei o título do slide 2." in again
    assert "O VGBL encolheu 8,4%" in again
    entry = harness.entry
    assert entry["titles"][1] == "O VGBL encolheu 8,4% em 12 meses"
    assert (entry["review_findings"], entry["slides_dropped"]) == (1, 0)
    assert entry["cost_usd"] == 1.4
    assert "levantou 1 ponto. O autor corrigiu ou respondeu cada um." in harness.text
    assert [len(r["slides"]) for r in harness.record["review"]["rounds"]] == [3, 1]


def test_the_reviewer_gets_each_query_once(harness: Harness) -> None:
    async def fix_with_a_new_query(tools: Tools, message: str) -> None:
        await call(tools, "run_sql", sql="SELECT 3", purpose="de novo")
        title = "O VGBL encolheu {q5[VGBL].cresc:abs pct1} em 12 meses"
        await call(tools, "fix_slide", position=2, changes={"title": title})
        await call(tools, "close_deck", closing=closing())

    harness.author.turns.append(fix_with_a_new_query)
    harness.reviewer.turns = [finds({2: finding()}), finds({})]
    harness.run()
    again = harness.reviewer.text(2)
    assert "Queries: q4, q5, q7" in again
    assert "## q7: de novo" in again
    assert "## q5" not in again


def test_an_adjustment_is_raised_only_once(harness: Harness) -> None:
    harness.reviewer.turns = [finds({1: finding("ajuste")})]
    harness.run()
    assert len(harness.author.heard) == 2
    assert len(harness.reviewer.heard) == 1  # nothing changed, and nothing was refused
    assert len(harness.entry["titles"]) == 2


def test_a_small_problem_in_the_fix_goes_back_too(harness: Harness) -> None:
    harness.author.turns += [_fix_the_second, _reword_the_second]
    small = finding("ajuste", "o título novo não diz a base")
    harness.reviewer.turns = [finds({2: finding()}), finds({2: small}), finds({})]
    harness.run()

    assert "- **ajuste, fusão**: o título novo não diz a base" in harness.author.text(3)
    assert asked(harness.reviewer.text(3)) == [2]
    entry = harness.entry
    assert entry["titles"][1] == "Em 12 meses, o VGBL recuou 8,4%"
    assert (entry["review_findings"], entry["slides_dropped"]) == (2, 0)
    assert "levantou 2 pontos. O autor corrigiu ou respondeu cada um." in harness.text


def test_the_deck_says_what_the_last_reading_left_open(harness: Harness) -> None:
    harness.author.turns += [_fix_the_second, _reword_the_second]
    harness.reviewer.turns = [finds({2: finding()}), *[finds({2: finding("ajuste")})] * 2]
    harness.run()
    assert len(harness.author.heard) == 3
    assert harness.entry["titles"][1] == "Em 12 meses, o VGBL recuou 8,4%"
    assert "levantou 3 pontos. O autor corrigiu ou respondeu 2." in harness.text


def test_a_small_fix_that_goes_wrong_is_undone(harness: Harness) -> None:
    harness.author.turns += [_fix_the_second, _reword_the_second]
    harness.reviewer.turns = [finds({2: finding(severity)}) for severity in ("grave", "ajuste")]
    harness.reviewer.turns.append(finds({2: finding()}))
    harness.run()
    entry = harness.entry
    assert entry["titles"][1] == "O VGBL encolheu 8,4% em 12 meses"
    assert (entry["review_findings"], entry["slides_dropped"]) == (3, 0)
    assert "O mercado parou de crescer" in harness.text  # and the summary is still there
    assert "levantou 3 pontos. O autor corrigiu ou respondeu 1." in harness.text


def test_a_fix_cut_short_by_the_budget_is_undone_if_it_went_wrong(harness: Harness) -> None:
    harness.author.turns.append(_fix_the_second)
    harness.author.fails_at = 2
    harness.reviewer.turns = [finds({2: finding("ajuste")}), finds({2: finding()})]
    harness.run()
    assert harness.entry["titles"][1] == "O VGBL tirou R$ 12,4 bi do mercado"
    assert harness.entry["slides_dropped"] == 0
    assert "levantou 2 pontos. O autor não respondeu." in harness.text


def test_a_fix_goes_out_even_if_nobody_read_it_again(harness: Harness) -> None:
    harness.author.turns.append(_fix_the_second)
    harness.reviewer.turns = [finds({2: finding()})]
    harness.reviewer.fails_at = 2
    harness.run()
    entry = harness.entry
    assert entry["titles"][1] == "O VGBL encolheu 8,4% em 12 meses"
    assert (entry["reviewed"], entry["slides_dropped"]) == (True, 0)


def test_a_slide_refused_to_the_end_is_left_out(harness: Harness) -> None:
    harness.author.turns = [_three_slides]
    harness.author.answer = "A query 3 prova o título."
    harness.reviewer.turns = [finds({3: finding()})] * 3
    harness.run()

    assert [asked(harness.reviewer.text(turn)) for turn in (1, 2, 3)] == [[0, 1, 2, 3], [3], [3]]
    assert "> A query 3 prova o título." in harness.reviewer.text(3)
    assert len(harness.author.heard) == 3
    entry = harness.entry
    assert len(entry["titles"]) == 2
    assert (entry["review_findings"], entry["slides_dropped"]) == (1, 1)  # one, refused 3 times
    assert "levantou 1 ponto. O autor corrigiu ou respondeu cada um. 1 página ficou de fora." in (
        harness.text
    )
    assert "O que esta edição mostra" in harness.text  # its summary was about three slides


def test_a_refused_summary_gives_way_to_the_titles(harness: Harness) -> None:
    harness.reviewer.turns = [finds({0: finding()})] * 3
    harness.run()
    assert len(harness.entry["titles"]) == 2
    assert "O mercado parou de crescer" not in harness.text
    assert "O que esta edição mostra" in harness.text
    assert "de fora" not in harness.text


def test_nothing_goes_out_when_too_little_is_left(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    harness.reviewer.turns = [finds({2: finding()})] * 3
    assert m.main(["--edition", "curta"]) == 1
    assert "the reviewer refused slides (2,)" in capsys.readouterr().err
    assert harness.store.objects == {}
    assert harness.emails == []


@pytest.mark.parametrize("trouble", ["no budget", "no session"])
def test_an_edition_without_a_review_says_so(harness: Harness, trouble: str) -> None:
    harness.reviewer.turns = []
    harness.reviewer.fails_at = 1
    harness.reviewer.broken = trouble == "no session"
    harness.run()
    entry = harness.entry
    assert (entry["reviewed"], entry["review_findings"]) == (False, 0)
    assert "Esta edição saiu sem a revisão do segundo agente." in harness.text


def test_an_author_out_of_budget_loses_only_what_is_wrong(harness: Harness) -> None:
    harness.author.turns = [_three_slides]
    harness.author.fails_at = 1
    harness.reviewer.turns = [finds({1: finding("ajuste"), 3: finding()})]
    harness.run()
    assert len(harness.author.heard) == len(harness.reviewer.heard) == 1
    assert len(harness.entry["titles"]) == 2
    text = harness.text
    assert "levantou 2 pontos. O autor não respondeu. 1 página ficou" in text


def test_the_reviewer_checks_the_data_on_its_own(harness: Harness) -> None:
    async def check(tools: Tools, message: str) -> None:
        assert "Automóvel" in await call(tools, "run_sql", sql="SELECT 3")
        await finds({})(tools, message)

    harness.reviewer.turns = [check]
    harness.run()
    assert harness.record["review"]["queries"] == ["SELECT 3"]
    assert harness.entry["queries_run"] == 6  # the pulse's and the author's


def test_an_incomplete_review_goes_back(harness: Harness) -> None:
    async def forget_one(tools: Tools, message: str) -> None:
        partial = {"slides": [{"slide": 0}, {"slide": 1}]}
        answer: dict[str, Any] = await tools["submit_review"]({"review": partial})
        assert answer["is_error"]
        assert "slide 2: missing" in answer["content"][0]["text"]
        await finds({})(tools, message)

    harness.reviewer.turns = [forget_one]
    harness.run()
    assert harness.entry["reviewed"] is True


def test_the_review_goes_on_without_images(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_pdf(pptx: Path) -> Path:
        raise RenderError("LibreOffice not found")

    monkeypatch.setattr(reviewer, "to_pdf", no_pdf)
    harness.run()
    assert {block["type"] for block in harness.reviewer.heard[0]} == {"text"}
    assert harness.entry["reviewed"] is True


def test_the_reviewer_session_is_isolated_and_capped(harness: Harness) -> None:
    harness.run()
    options = harness.reviewer.options
    assert options is not None
    assert options.max_budget_usd == 0.75  # half of what the author may spend
    assert options.allowed_tools == [
        "mcp__bq__describe_table",
        "mcp__bq__run_sql",
        "mcp__bq__submit_review",
    ]
    given = options.system_prompt
    assert isinstance(given, dict)
    prompt = Path(given["path"]).read_text(encoding="utf-8")
    assert "about 12 queries" in prompt
    assert '"grave" | "ajuste"' in prompt
    assert "Prudential" in prompt  # the mergers
