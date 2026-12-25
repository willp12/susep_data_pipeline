import re
from pathlib import Path

from src.deck.builder import build_deck
from src.deck.spec import ContentSlide, Deck, Table
from src.story.corrections import (
    corrections_page,
    load_batches,
    pending_batches,
    render_corrections,
)
from tests.story._data import COVERAGE

_DBT_TESTS = Path(__file__).resolve().parents[2] / "dbt" / "tests"


def test_every_batch_fits_on_its_page(tmp_path: Path) -> None:
    pages = tuple(corrections_page(batch, COVERAGE).slide for batch in load_batches())
    assert build_deck(Deck(title="-", slides=pages), tmp_path / "deck.pptx") == []


def test_every_edition_is_a_stem() -> None:
    stems = [stem for batch in load_batches() for item in batch.items for stem in item.editions]
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}(_\d+)?", stem) for stem in stems)


def test_the_title_counts_each_edition_once() -> None:
    batch = load_batches()[0]
    mentions = [stem for item in batch.items for stem in item.editions]
    assert batch.editions == len(set(mentions)) < len(mentions)
    page = corrections_page(batch, COVERAGE)
    assert page.slide.title.startswith(f"Correção: {batch.editions} edições")


def test_same_day_editions_are_listed_once() -> None:
    slide = corrections_page(load_batches()[0], COVERAGE).slide
    assert isinstance(slide, ContentSlide)
    table = slide.exhibits[0].visual
    assert isinstance(table, Table)
    assert table.rows[0][-1] == "31/08, 26/10, 02/11, 09/11, 15/12"  # 26/10 had two


def test_every_correction_is_watched_in_the_marts() -> None:
    """A dbt test holds the right figure of each theme, so that the error can't come back unseen."""
    watched = (_DBT_TESTS / "assert_published_errors_stay_fixed.sql").read_text(encoding="utf-8")
    topics = [item.topic for batch in load_batches() for item in batch.items]
    assert [topic for topic in topics if f"'{topic}'" not in watched] == []


def test_a_batch_goes_out_once() -> None:
    first = load_batches()[0]
    assert first in pending_batches({"reports": [{"stem": "2026-12-21"}]})
    printed = {"reports": [{"stem": "2026-12-28", "corrections": [first.id]}]}
    assert first not in pending_batches(printed)


def test_the_agent_reads_what_was_wrong_and_what_is_right() -> None:
    text = render_corrections({})
    assert "Prudential: foi publicado “+519% em 2025”; o correto é +19%" in text
    assert len(text.splitlines()) == sum(len(batch.items) for batch in load_batches())


def test_what_an_edition_corrected_joins_the_list() -> None:
    found = {"edition": "2026-11-16", "said": "o Crédito quebrou", "shown": "O Crédito voltou"}
    manifest = {"reports": [{"stem": "2026-11-16"}, {"stem": "2027-01-04", "retractions": [found]}]}
    assert render_corrections(manifest).splitlines()[-1] == (
        "- A edição 2026-11-16 publicou “o Crédito quebrou”. "
        "A 2027-01-04 corrigiu: O Crédito voltou."
    )
