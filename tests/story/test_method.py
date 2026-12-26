from pathlib import Path

from src.deck.builder import build_deck
from src.deck.spec import ContentSlide, Deck, Table
from src.story.claims import Check
from src.story.method import method_page
from src.story.results import Result
from src.story.slides import Page
from tests.story._data import COVERAGE, RESULTS

_CHECK = Check(claim="x", test="q1.maior")


def _page(queries: set[int], checks: int) -> Page:
    slide = ContentSlide.model_construct(tracker="x", title="x")
    return Page(slide, frozenset(queries), (_CHECK,) * checks)


def _table(slide: ContentSlide) -> Table:
    table = slide.exhibits[0].visual
    assert isinstance(table, Table)
    return table


def test_each_query_lists_the_pages_that_use_it() -> None:
    pages = {2: _page({1, 2}, 1), 3: _page({2}, 2), 4: _page({3}, 1)}
    slide = method_page(pages, RESULTS, COVERAGE)
    assert "4 afirmações passaram por testes" in slide.title
    assert _table(slide).rows == (
        ("1", "Prêmio do mercado, 12 meses até out/26", "1", "2"),
        ("2", "Sinistralidade de Danos por trimestre", "4", "2, 3"),
        ("3", "Variação do prêmio por linha", "3", "4"),
    )


_LONGEST_REVIEW = (
    "Um segundo agente leu cada página contra os dados e levantou 14 pontos. "
    "O autor não respondeu. 2 páginas ficaram de fora."
)


def test_a_long_list_of_queries_still_fits(tmp_path: Path) -> None:
    purpose = "Prêmio e sinistralidade por grupo econômico, linha de negócio e trimestre desde 2023"
    results = {n: Result(n, purpose, "SELECT 1", [{"x": 1}] * 1200) for n in range(1, 25)}
    pages = {number: _page(set(range(1, 25)), 8) for number in range(2, 9)}
    slide = method_page(pages, results, COVERAGE, _LONGEST_REVIEW)
    rows = _table(slide).rows
    assert len(rows) == 14
    assert rows[-1][1] == "Outras 11, no apêndice de SQL"
    assert build_deck(Deck(title="-", slides=(slide,)), tmp_path / "deck.pptx") == []
