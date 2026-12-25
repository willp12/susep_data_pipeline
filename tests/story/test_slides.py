from typing import Any

import pytest
from pydantic import ValidationError

from src.deck.spec import ContentSlide, SummarySlide
from src.story.draft import ClosingDraft, SlideDraft
from src.story.slides import Verdict, explain, resolve_slide, resolve_summary
from tests.story._data import COVERAGE, RESULTS, closing, slide


def _resolve(raw: dict[str, Any]) -> Verdict:
    return resolve_slide(SlideDraft.model_validate(raw), RESULTS, COVERAGE, str)


def test_a_good_slide_comes_back_finished() -> None:
    verdict = _resolve(slide())
    assert verdict.problems == ()
    assert verdict.page is not None
    page = verdict.page.slide
    assert isinstance(page, ContentSlide)
    assert page.title.replace("\u00a0", " ") == (
        "A sinistralidade de Danos subiu 8,3 pontos em um ano, para 51,5%, a maior da série"
    )
    assert page.source == "Fonte: SUSEP/SES, carga de 15/12/2026; queries 2, 3"
    assert verdict.page.queries == {2, 3}


def test_the_speaker_notes_carry_the_tests_and_the_sql() -> None:
    page = _resolve(slide()).page
    assert page is not None
    assert "- a maior da série: q2[last].maior" in page.slide.notes
    assert "Query 2: Sinistralidade de Danos por trimestre (4 linhas)\nSELECT 2" in page.slide.notes


def test_everything_wrong_comes_back_at_once() -> None:
    verdict = _resolve(
        slide(
            title="A sinistralidade subiu 8 pontos e {q9.x} caiu",
            checks=[{"claim": "caiu", "test": "q2[last].var < 0"}],
        )
    )
    assert verdict.page is None
    text = "\n".join(verdict.problems)
    assert '"8 pontos" was typed by hand' in text
    assert "there is no q9" in text
    assert 'check "caiu" is FALSE' in text


@pytest.mark.parametrize("word", ["maior", "única", "só", "todas", "dobrou", "recorde"])
def test_a_strong_word_in_a_headline_needs_its_own_check(word: str) -> None:
    title = f"A linha que {word} alcançou {{q2[last].bruta:pct1}}"
    refused = _resolve(slide(title=title, checks=[{"claim": "x", "test": "q2[last].maior"}]))
    assert any(f'"{word}"' in problem and "is a claim" in problem for problem in refused.problems)
    accepted = _resolve(slide(title=title, checks=[{"claim": word, "test": "q2[last].maior"}]))
    assert accepted.problems == ()


def test_text_that_does_not_fit_is_refused_with_a_measure() -> None:
    verdict = _resolve(slide(title="A sinistralidade de Danos subiu muito " * 6))
    assert any("the title takes" in problem for problem in verdict.problems)


def test_a_chart_problem_names_the_exhibit() -> None:
    raw = slide()
    raw["exhibits"][0]["chart"]["query"] = 5
    assert _resolve(raw).problems == ("exhibit 1, line: q5 returned no rows",)


def test_a_marimekko_takes_the_page_and_says_what_it_folded() -> None:
    chart = {"kind": "marimekko", "query": 4, "names": "linha", "parts": "marca"}
    exhibit = {"title": "Quem lidera", "unit": "% do prêmio emitido", "text": ["Porto lidera."]}
    exhibit |= {"chart": {**chart, "value": "premio", "format": "bi1"}}
    with pytest.raises(ValidationError, match="takes the whole page: leave out the panel"):
        SlideDraft.model_validate(slide(exhibits=[exhibit]))
    page = _resolve(slide(exhibits=[exhibit], panel=None, note="Prêmio emitido.")).page
    assert page is not None
    assert page.slide.source == (
        "Prêmio emitido. Outras linhas: Rural e Aeronáutico. "
        "Fonte: SUSEP/SES, carga de 15/12/2026; queries 2, 4"
    )


def test_the_summary_is_tested_like_a_slide() -> None:
    good = resolve_summary(ClosingDraft.model_validate(closing()), RESULTS, COVERAGE)
    assert good.page is not None
    assert isinstance(good.page.slide, SummarySlide)
    assert good.page.slide.blocks[0].number == "−0,2%"

    raw = closing(title="O maior mercado do mundo parou")
    refused = resolve_summary(ClosingDraft.model_validate(raw), RESULTS, COVERAGE)
    assert any('"maior"' in problem for problem in refused.problems)


def test_validation_errors_say_where() -> None:
    raw = slide(checks=[])
    raw["exhibits"][0]["chart"]["format"] = None
    with pytest.raises(ValidationError) as error:
        SlideDraft.model_validate(raw)
    lines = explain(error.value)
    assert "exhibits.0.chart.line.format: Input should be a valid string" in lines
    assert any(line.startswith("checks:") for line in lines)
