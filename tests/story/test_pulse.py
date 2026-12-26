import re
from pathlib import Path
from typing import Any

import pytest

from src.deck.builder import build_deck
from src.deck.spec import Cell, ContentSlide, Deck, Table
from src.deck.theme import Color
from src.story.pulse import Pulse, pulse_page
from tests.story._data import COVERAGE, PULSE, alert, line, pulse

_MART = Path(__file__).resolve().parents[2] / "dbt" / "models" / "marts" / "fct_pulso.sql"


def _slide(shown: Pulse) -> ContentSlide:
    slide = pulse_page(shown, COVERAGE).slide
    assert isinstance(slide, ContentSlide)
    return slide


def _table(shown: Pulse) -> Table:
    table = _slide(shown).exhibits[0].visual
    assert isinstance(table, Table)
    return table


def _readings(shown: Pulse) -> list[tuple[str, str]]:
    panel = _slide(shown).panel
    assert panel
    return [(item.heading, item.text) for item in panel.items]


def test_every_line_stands_next_to_its_normal() -> None:
    first, second = _table(PULSE).rows
    assert first == (
        "**Automóvel**",
        "64,3",
        "+5,9%",
        "+3,9%",
        Cell(text="+5,2%", color=Color.MUTED),
        "62,5%",
        Cell(text="59,7%", color=Color.MUTED),
        "22,0%",
        Cell(text="21,0%", color=Color.MUTED),
    )
    assert second[5] == Cell(text="**203,0%**", fill=Color.ALERT)


def test_a_rate_that_does_not_exist_is_a_dash() -> None:
    vgbl = line("VGBL", valor_comissao=None, normal_comissao=None, alerta_comissao=None)
    (row,) = _table(pulse([vgbl])).rows
    assert row[7:] == ("–", Cell(text="–", color=Color.MUTED))


def test_one_alert_is_told_in_full() -> None:
    assert _slide(PULSE).title == (
        "A linha Crédito está fora do padrão em out/26: sinistralidade de 203,0%, "
        "e o normal é 65,7%"
    )
    assert _readings(PULSE)[0] == (
        "Crédito: sinistralidade de 203,0%",
        "O normal é 65,7%. São R$ 967 mi a mais em 3 meses, 37% deles em Atradius. "
        "3º mês seguido em alerta.",
    )


def test_a_fall_in_premium_is_not_a_negative_growth() -> None:
    fall = alert(
        "VGBL",
        indicador="crescimento",
        valor=-0.244,
        normal=0.104,
        impacto=-15.5e9,
        meses_em_alerta=1,
        principal_grupo="Brasilprev",
        parte_do_grupo=1.08,
    )
    shown = pulse([line("VGBL")], fall)
    assert _slide(shown).title.endswith("queda de 24,4% no prêmio, e o normal é alta de 10,4%")
    assert _readings(shown)[0] == (
        "VGBL: queda de 24,4% no prêmio",
        "O normal é alta de 10,4%. São R$ 15,5 bi a menos em 3 meses, todos em Brasilprev. "
        "Alerta novo.",
    )


@pytest.mark.parametrize(
    ("names", "title"),
    [
        ([], "Nenhuma linha está fora do padrão em out/26"),
        (["Rural", "Crédito"], "2 linhas estão fora do padrão em out/26: Rural e Crédito"),
        (["A", "B", "C", "D"], "4 linhas estão fora do padrão em out/26: A, B, C e D"),
        (["A", "B", "C", "D", "E"], "5 linhas estão fora do padrão em out/26"),
        (["Crédito", "Crédito"], "A linha Crédito está fora do padrão em out/26: "),
        (["Demais linhas"], "As demais linhas, somadas, estão fora do padrão em out/26: "),
    ],
)
def test_the_title_names_the_lines(names: list[str], title: str) -> None:
    shown = _slide(pulse([line("Rural")], *map(alert, names))).title
    assert shown == title if title[-1] != " " else shown.startswith(title)


@pytest.mark.parametrize(("alerts", "headings"), [("", "N"), ("AB", "ABN"), ("ABCD", "ABC")])
def test_the_panel_reads_the_largest_alerts_first(alerts: str, headings: str) -> None:
    readings = _readings(pulse([line("A")], *map(alert, alerts)))
    assert "".join(heading[0] for heading, _ in readings) == headings


def test_the_whole_market_is_one_of_the_readings() -> None:
    lines = [
        line("A", valor_crescimento=0.2, valor_comissao=0.1),
        line("B", valor_sinistralidade=0.1),
        line("C", valor_sinistralidade=None, valor_comissao=None),
    ]
    assert _readings(pulse(lines, alert("A")))[-1] == (
        "No conjunto das linhas",
        "O prêmio cresce menos que o normal em 2 de 3. A sinistralidade está acima do normal "
        "em 1 de 2, e a comissão, em 1 de 2.",
    )


def test_all_or_none_is_said_in_words() -> None:
    lines = [line("A", valor_comissao=0.1), line("B", valor_comissao=0.1)]
    text = _readings(pulse(lines))[0][1]
    assert "menos que o normal em todas. " in text
    assert "e a comissão, em nenhuma." in text


def test_the_busiest_month_fits_the_page(tmp_path: Path) -> None:
    name = "Patrimonial massificado"
    wide: dict[str, Any] = {
        "premio_12m": 135.3e9,
        "variacao_12m": -0.2222,
        "valor_crescimento": -0.7272,
        "alerta_crescimento": True,
        "valor_sinistralidade": -1.2222,
        "alerta_sinistralidade": True,
    }
    busy = alert(name, impacto=-18.2e9, valor=-1.2222, principal_grupo="Zurich Santander")
    shown = pulse([line(name, **wide)] * 16, busy, busy, busy)
    assert build_deck(Deck(title="-", slides=(_slide(shown),)), tmp_path / "deck.pptx") == []


def test_the_page_can_be_traced() -> None:
    page = pulse_page(PULSE, COVERAGE)
    assert page.queries == {1, 2}
    assert page.slide.source.endswith("carga de 15/12/2026; queries 1, 2")
    assert "Query 1: Pulso: cada linha (2 linhas)\nSELECT 1" in page.slide.notes


def test_the_page_quotes_the_rule_of_the_mart() -> None:
    rule = dict(re.findall(r"{% set (\w+) = (\d+) %}", _MART.read_text(encoding="utf-8")))
    source = _slide(PULSE).source
    assert f"das {rule['windows']} janelas de 3 meses" in source
    assert f"a {rule['deviations']} desvios ou mais" in source
    assert f"R$ {int(rule['smallest_impact']) // 10**6} milhões ou mais" in source
