import pytest

from src.deck.spec import ContentSlide
from src.story.draft import SlideDraft, describe
from src.story.edition import SHORT
from src.story.results import StoryError
from src.story.retractions import Retraction, check_quote, erratum, label
from src.story.slides import Verdict, resolve_slide
from src.story.storyline import Storyline
from tests.story._data import COVERAGE, RESULTS, slide

_TEXT = """\
## 3. PRUDENTIAL — crescimento de **+519%** em 2025

A seguradora “saiu do zero”
e virou a *maior* do ramo.
"""


def _published(edition: str) -> str:
    if edition != "2026-06-21_2":
        raise FileNotFoundError(edition)
    return _TEXT


def _said(text: str, edition: str = "2026-06-21_2") -> Retraction:
    return Retraction(edition=edition, said=text)


@pytest.mark.parametrize(
    "quote",
    [
        "PRUDENTIAL — crescimento de **+519%** em 2025",
        "Prudential - crescimento de +519% em 2025",
        'A seguradora "saiu do zero" e virou a maior do ramo.',
    ],
)
def test_a_quote_is_found_whatever_its_marks(quote: str) -> None:
    check_quote(_said(quote), _published)


@pytest.mark.parametrize(
    ("item", "problem"),
    [
        (_said("A Prudential cresceu 519% em 2025"), "doesn't say"),
        (_said("PRUDENTIAL … em 2025"), "without cuts"),
        (_said("crescimento de +519%"), "too short"),
        (_said("crescimento de +519% em 2025", "2026-06-21"), "there is no edition 2026-06-21;"),
    ],
)
def test_a_correction_needs_what_was_published(item: Retraction, problem: str) -> None:
    with pytest.raises(StoryError, match=problem):
        check_quote(item, _published)


def _resolve(*items: Retraction) -> Verdict:
    raw = slide(corrects=[item.model_dump() for item in items], note="Bruta de resseguro")
    return resolve_slide(SlideDraft.model_validate(raw), RESULTS, COVERAGE, _published)


def test_the_slide_says_which_edition_it_corrects() -> None:
    item = _said("crescimento de +519% em 2025")
    page = _resolve(item).page
    assert page is not None
    assert page.corrects == (item,)
    assert isinstance(page.slide, ContentSlide)
    assert page.slide.source == (
        "Bruta de resseguro. Corrige a edição de 21/06/2026: “crescimento de +519% em 2025”. "
        "Fonte: SUSEP/SES, carga de 15/12/2026; queries 2, 3"
    )


def test_a_wrong_quote_stops_the_slide() -> None:
    verdict = _resolve(_said("a seguradora encolheu em 2025"))
    assert verdict.page is None
    assert verdict.problems[0].startswith("corrects: edition 2026-06-21_2 doesn't say")


def test_two_corrections_share_the_page() -> None:
    items = [_said("um dois três quatro"), _said("cinco seis sete oito", "2026-07-05")]
    assert label(items) == "corrige a edição de 21/06/2026 e 05/07/2026"
    assert label([items[0], items[0]]) == "corrige a edição de 21/06/2026"
    assert erratum(items) == (
        "Corrige a edição de 21/06/2026: “um dois três quatro”. "
        "Corrige a edição de 05/07/2026: “cinco seis sete oito”"
    )


def test_the_deck_lists_what_it_corrected() -> None:
    story = Storyline(SHORT, COVERAGE, lambda: RESULTS, _published)
    assert story.submit(1, slide()).accepted
    said = {"edition": "2026-06-21_2", "said": "crescimento de +519% em 2025"}
    reply = story.submit(2, slide(corrects=[said]))
    assert reply.accepted, reply.text
    assert "Corrige a edição de 21/06/2026" in reply.text
    assert story.retractions == [{**said, "shown": story.pages[1].slide.title}]
    assert [page.slide.tracker for page in story.pages] == [
        "1  Sinistralidade",
        "1  Sinistralidade · corrige a edição de 21/06/2026",  # still the same section
    ]


def test_the_instructions_explain_the_field() -> None:
    text = describe(SlideDraft)
    assert "corrects?: Retraction[]; // up to 2; only if it proves" in text
    assert "type Retraction = {" in text
