from dataclasses import replace
from datetime import date

import pytest

from src.story.edition import SHORT
from src.story.markdown import write_deck, write_page
from src.story.storyline import Storyline
from tests.story._data import COVERAGE, RESULTS, chart_slide, closing, slide


@pytest.fixture
def text() -> str:
    chart = {"kind": "marimekko", "query": 4, "names": "linha", "parts": "marca"}
    shares = chart_slide({**chart, "value": "premio", "format": "bi1"}, "R$ bilhões")
    story = Storyline(SHORT, COVERAGE, lambda: RESULTS)
    for position, raw in enumerate([slide(), shares], start=1):
        reply = story.submit(position, raw)
        assert reply.accepted, reply.text
    assert story.close(closing()).accepted
    return write_deck(story.deck()).replace("\u00a0", " ")


def test_pages_are_titled_with_their_printed_number(text: str) -> None:
    assert text.startswith("Edição curta, com dados até outubro de 2026")
    assert "## Sumário executivo\n\n**O mercado parou de crescer" in text
    assert "- **−0,2%** Prêmio em 12 meses, a R$ 389,2 bi. O VGBL encolheu" in text
    assert "### 3. A sinistralidade de Danos subiu 8,3 pontos" in text


def test_the_lines_of_the_cover_are_paragraphs() -> None:
    coverage = replace(COVERAGE, unchecked_since=date(2026, 12, 15))
    story = Storyline(SHORT, coverage, lambda: RESULTS)
    story.submit(1, slide())
    story.submit(2, slide(title="Danos subiu {q2[last].var:pp1}"))
    text = write_deck(story.deck())
    assert text.startswith(
        "Edição curta, com dados até outubro de 2026\n\nDados conferidos com a SUSEP em 15/12/2026"
    )


def test_each_chart_comes_with_its_figures(text: str) -> None:
    assert "|  | Danos |\n| --- | --- |\n| 4T25 | 44,9% |" in text
    assert "| Automóvel | R$ 35,0 bi | Porto 46%, HDI/Yelum 29%, Tokio Marine 26% |" in text


def test_a_page_alone_can_leave_the_figures_out() -> None:
    story = Storyline(SHORT, COVERAGE, lambda: RESULTS)
    story.submit(1, slide())
    text = write_page(story.pages[0].slide, data=False)
    assert "| 4T25 |" not in text
    assert "O 4T25 marcou 44,9%." in text
