import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from src.deck.spec import ContentSlide, CoverSlide, SummarySlide
from src.story.corrections import corrections_page, load_batches
from src.story.edition import SHORT
from src.story.pulse import pulse_page
from src.story.results import Result
from src.story.storyline import Storyline, UnfinishedDeckError
from tests.story._data import COVERAGE, PULSE, RESULTS, chart_slide, closing, slide

_BLOCKS = closing()["blocks"]


@pytest.fixture
def story() -> Storyline:
    return Storyline(SHORT, COVERAGE, lambda: RESULTS)


def _second() -> dict[str, Any]:
    chart = {"kind": "waterfall", "query": 3, "names": "linha", "value": "var", "format": "+bi1"}
    return chart_slide(
        chart,
        "R$ bilhões, 12 meses",
        section="Mercado",
        title="O VGBL tirou {q3[VGBL].var:abs bi1} do mercado",
        checks=[{"claim": "tirou", "test": "q3[VGBL].var < 0"}],
    )


def _fill(story: Storyline) -> None:
    assert story.submit(1, slide()).accepted
    assert story.submit(2, _second()).accepted


def test_an_accepted_slide_is_read_back(story: Storyline) -> None:
    reply = story.submit(1, slide())
    assert reply.accepted
    assert "**A sinistralidade de Danos subiu" in reply.text
    assert "O 4T25 marcou" in reply.text


def test_a_refused_slide_stays_out(story: Storyline) -> None:
    reply = story.submit(1, slide(title="Subiu 8%"))
    assert not reply.accepted
    assert "slide 1 is not in the deck yet:\n- title:" in reply.text
    assert story.pages == []


def test_a_malformed_slide_is_explained(story: Storyline) -> None:
    reply = story.submit(1, {"section": "x", "titulo": "y"})
    assert not reply.accepted
    assert "- title: Field required" in reply.text
    assert "- titulo: Extra inputs are not permitted" in reply.text


def test_fixing_changes_only_what_was_sent(story: Storyline) -> None:
    story.submit(1, slide(title="Subiu 8%"))
    assert story.fix(1, {"title": "A taxa foi a {q2[last].bruta:pct1}"}).accepted
    assert story.pages[0].slide.title.endswith("51,5%")
    assert "no slide 2 to fix" in story.fix(2, {}).text


def test_a_failed_rewrite_blocks_the_closing(story: Storyline) -> None:
    _fill(story)
    story.fix(2, {"title": "Caiu 8%"})
    assert "slides still rejected: 2" in story.close(closing()).text
    story.submit(2, _second())
    assert story.close(closing()).accepted


def test_positions_follow_the_edition(story: Storyline) -> None:
    assert "from 1 to 3" in story.submit(4, slide()).text


def test_closing_needs_enough_slides(story: Storyline) -> None:
    story.submit(1, slide())
    assert "too few slides. 1 accepted; this edition takes 2 to 3" in story.close(closing()).text
    assert "Send the missing slides" in story.missing


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"questions": ["só uma"]}, "questions: Tuple should have at least 2 items"),
        ({"cover": {"query": 2, "column": "bruta", "caption": "x"}}, "needs 6 or more"),
        ({"cover": {"query": 4, "column": "marca", "caption": "x"}}, "needs 6 or more"),
        ({"title": "O mercado caiu 2%"}, "typed by hand"),
        ({"blocks": _BLOCKS[:2]}, "blocks: Tuple should have at least 3 items"),
        ({"blocks": [*_BLOCKS, _BLOCKS[0]]}, "blocks: Tuple should have at most 3 items"),
        ({"blocks": [*_BLOCKS[:2], {**_BLOCKS[2], "color": "amber"}]}, "blocks.2.color"),
    ],
)
def test_a_bad_closing_is_explained(
    story: Storyline, changes: dict[str, Any], complaint: str
) -> None:
    _fill(story)
    reply = story.close(closing(**changes))
    assert not reply.accepted
    assert complaint in reply.text
    assert not story.closed
    assert "Call close_deck" in story.missing


def test_the_deck_has_cover_summary_pages_appendix_and_method(story: Storyline) -> None:
    _fill(story)
    story.close(closing())
    story.appendix = [
        pulse_page(PULSE, COVERAGE),
        corrections_page(load_batches()[0], COVERAGE),
    ]
    deck = story.deck()

    kinds = [type(item) for item in deck.slides]
    assert kinds == [CoverSlide, SummarySlide, *[ContentSlide] * 5]
    assert [item.tracker for item in deck.slides[1:]] == [  # type: ignore[union-attr]
        "Sumário executivo",
        "1  Sinistralidade",
        "2  Mercado",
        "Pulso do mercado",
        "Correções",
        "Metodologia e rastreabilidade",
    ]
    cover = deck.slides[0]
    assert isinstance(cover, CoverSlide)
    assert cover.subtitle == "Edição curta, com dados até outubro de 2026"
    assert len(cover.bars) == 9


def test_the_cover_says_when_the_data_may_be_behind(story: Storyline) -> None:
    _fill(story)
    story.coverage = replace(COVERAGE, unchecked_since=date(2026, 12, 15))
    cover = story.deck().slides[0]
    assert isinstance(cover, CoverSlide)
    assert cover.subtitle == (
        "Edição curta, com dados até outubro de 2026\n"
        "Dados conferidos com a SUSEP em 15/12/2026: pode haver mais novos"
    )


def test_the_record_keeps_tests_and_rows_by_page(story: Storyline) -> None:
    _fill(story)
    story.close(closing())
    record = json.loads(json.dumps(story.record(story.deck())))
    assert [page["page"] for page in record["pages"]] == [2, 3, 4]
    assert record["pages"][1]["checks"] == [{"claim": "a maior da série", "test": "q2[last].maior"}]
    assert [query["query_no"] for query in record["queries"]] == [1, 2, 3]
    assert record["queries"][1]["rows"][-1]["bruta"] == 0.515
    assert record["period"] == "2026-10"
    assert len(record["questions"]) == 2


def test_a_deck_that_changes_has_to_be_closed_again(story: Storyline) -> None:
    _fill(story)
    assert story.close(closing()).accepted
    assert story.missing is None

    assert story.fix(1, {"section": "Danos"}).accepted
    assert not story.closed
    assert "Call close_deck" in (story.missing or "")

    story.close(closing())
    story.drop(2)
    assert not story.closed


def test_a_reviewer_reads_what_will_be_printed(story: Storyline) -> None:
    _fill(story)
    titles = [page.slide.title for page in story.sheets().values()]
    printed = [slide.title for slide in story.deck().slides[1:-1]]
    assert list(story.sheets()) == [0, 1, 2]
    assert titles == printed
    story.close(closing())
    assert story.sheets()[0].slide.title.startswith("O mercado parou de crescer")


def test_a_deck_left_open_still_has_a_summary(story: Storyline) -> None:
    _fill(story)
    deck = story.deck()
    summary = deck.slides[1]
    assert isinstance(summary, SummarySlide)
    assert [block.number for block in summary.blocks] == ["p. 3", "p. 4"]
    assert story.questions == []


def test_too_few_slides_make_no_deck(story: Storyline) -> None:
    story.submit(1, slide())
    with pytest.raises(UnfinishedDeckError, match="1 accepted; this edition takes 2 to 3"):
        story.deck()


def test_queries_that_arrive_later_are_seen() -> None:
    results: dict[int, Result] = {}
    story = Storyline(SHORT, COVERAGE, lambda: results)
    assert not story.submit(1, slide()).accepted
    results.update(RESULTS)
    assert story.submit(1, slide()).accepted
