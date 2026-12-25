from datetime import date

import pytest

from src.agent.brief import build_system_prompt
from src.story.corrections import load_batches
from src.story.edition import EDITIONS
from tests.agent._fakes import FakeStore
from tests.story._data import COVERAGE, PULSE


def _prompt(edition: str, mode: str, *, pending: bool = False) -> str:
    return build_system_prompt(
        edition=EDITIONS[edition],
        mode=mode,
        coverage=COVERAGE,
        today=date(2026, 12, 28),
        store=FakeStore(),
        pulse=PULSE,
        pending=load_batches() if pending else (),
    )


def test_the_edition_says_what_is_due() -> None:
    prompt = _prompt("completa", "panorama")
    assert "Today is 28/12/2026. The data goes up to out/26, loaded on 15/12/2026." in prompt
    assert "This edition takes 5 to 9 slides" in prompt
    assert "A new month arrived" in prompt


@pytest.mark.parametrize(
    ("mode", "words"), [("deep-dive", "read_report"), ("novo ângulo", "new angle")]
)
def test_a_short_edition_carries_its_mode(mode: str, words: str) -> None:
    edition = _prompt("curta", mode).split("## This edition")[1].split("\n## ")[0]
    assert "one** question" in edition
    assert words in edition


def test_the_fields_of_every_chart_are_explained() -> None:
    prompt = _prompt("curta", "deep-dive")
    assert "type Slide = {" in prompt
    assert "type Marimekko = {" in prompt
    assert "type Closing = {" in prompt


def test_what_was_wrong_and_what_merged_is_always_there() -> None:
    prompt = _prompt("curta", "deep-dive")
    assert "## Correções de edições anteriores" in prompt
    assert "Prudential: foi publicado" in prompt
    assert "## Fusões e migrações de carteira" in prompt
    assert "incorpora a XS2" in prompt
    assert "A page with them goes out" not in prompt


def test_the_agent_is_told_when_the_corrections_page_goes_out() -> None:
    assert "A page with them goes out" in _prompt("completa", "panorama", pending=True)
