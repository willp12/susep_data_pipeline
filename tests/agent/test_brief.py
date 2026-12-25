from datetime import date

import pytest

from src.agent.brief import build_system_prompt
from src.story.corrections import load_batches
from src.story.edition import EDITIONS
from src.story.pulse import Pulse
from tests.story._data import COVERAGE, PULSE, line, pulse

_MANIFEST = {
    "reports": [
        {"stem": "2026-05-25", "titles": ["4. Crédito Interno: segundo ciclo de deterioração"]},
        {
            "stem": "2026-12-21",
            "titles": ["Pessoas Coletivo encolheu"],
            "retractions": [{"edition": "2026-05-25", "said": "segundo ciclo", "shown": "Subiu"}],
        },
    ]
}


def _prompt(edition: str, mode: str, *, pending: bool = False, now: Pulse = PULSE) -> str:
    return build_system_prompt(
        edition=EDITIONS[edition],
        mode=mode,
        coverage=COVERAGE,
        today=date(2026, 12, 28),
        manifest=_MANIFEST,
        pulse=now,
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


def _section(prompt: str, name: str) -> str:
    return prompt.split(f"\n## {name}\n")[1].split("\n## ")[0]


def test_a_line_in_alert_comes_with_what_was_said_about_it() -> None:
    section = _section(_prompt("curta", "deep-dive"), "Pulso do mercado")
    assert section.endswith(
        "**Crédito**\n- 2026-05-25: 4. Crédito Interno: segundo ciclo de deterioração\n"
    )
    calm = _prompt("curta", "deep-dive", now=pulse([line("Automóvel")]))
    assert "What earlier editions said" not in calm


def test_the_prompt_has_the_latest_editions_and_the_map_of_all() -> None:
    prompt = _prompt("curta", "novo ângulo")
    assert "### 2026-12-21\n- Pessoas Coletivo encolheu" in _section(prompt, "Histórico de edições")
    covered = _section(prompt, "O que já foi coberto")
    assert "- Pessoas Coletivo: edições 1, a última 2026-12-21" in covered
    assert "- Rural: nunca" in covered


def test_what_was_wrong_and_what_merged_is_always_there() -> None:
    prompt = _prompt("curta", "deep-dive")
    assert "## Correções de edições anteriores" in prompt
    assert "Prudential: foi publicado" in prompt
    assert "A edição 2026-05-25 publicou “segundo ciclo”" in prompt
    assert "## Fusões e migrações de carteira" in prompt
    assert "incorpora a XS2" in prompt
    assert "A page with them goes out" not in prompt


def test_the_agent_is_told_when_the_corrections_page_goes_out() -> None:
    assert "A page with them goes out" in _prompt("completa", "panorama", pending=True)
