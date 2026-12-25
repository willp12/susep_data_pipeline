import json
import re
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.agent.brief import build_system_prompt
from src.agent.tools.bq_query import run_sql
from src.story.corrections import load_batches
from src.story.draft import SlideDraft
from src.story.edition import EDITIONS
from src.story.pulse import Pulse
from src.story.results import Result
from src.story.slides import resolve_slide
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


_MARTS = Path(__file__).resolve().parents[2] / "dbt" / "models" / "marts"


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


def test_the_cuts_have_the_names_of_the_mart() -> None:
    """In the prompt and in the glossary: a query with another name comes back empty."""
    model = (_MARTS / "fct_indicadores.sql").read_text(encoding="utf-8")
    cuts = re.findall(r"^    '([^']+)': ", model, re.MULTILINE)
    assert len(cuts) == 10

    heading = "Data you can reach (via the `bq` tools)"
    data = " ".join(_section(_prompt("curta", "deep-dive"), heading).split())
    glossary = (_MARTS / "_models.yml").read_text(encoding="utf-8")
    documented = glossary.split("- name: recorte")[1].split("- name: ")[0]
    assert [cut for cut in cuts if f"`{cut}`" not in data] == []
    assert re.findall(r"'([^']+)'", documented)[:10] == cuts


def test_the_example_would_be_accepted() -> None:
    """The agent copies it, so the query has to run and the slide has to pass, on real figures."""
    example = _prompt("curta", "deep-dive").split("\n## Example\n")[1]
    sql = example.split("```sql\n")[1].split("```")[0]
    client = MagicMock()
    client.query.return_value.total_bytes_processed = 0
    run_sql(sql, client=client)
    assert client.query.call_count == 2

    columns = ("trimestre", "bruta", "var_ano", "var_liquida", "maior_desde_2t24")
    assert all(re.search(rf"\b{column}\b", sql) for column in columns)
    quarters = (
        ("2024-06-01", 0.5576, 0.0889, 0.0178, False),
        ("2025-09-01", 0.4315, -0.0471, 0.0092, False),
        ("2026-09-01", 0.5146, 0.0831, 0.0256, True),
    )
    rows = [dict(zip(columns, quarter, strict=True)) for quarter in quarters]
    sent = json.loads(example.split("```json\n")[1].split("```")[0])
    draft = SlideDraft.model_validate(sent["slide"])
    verdict = resolve_slide(draft, {4: Result(4, "Exemplo", sql, rows)}, COVERAGE, str)
    assert verdict.problems == ()
