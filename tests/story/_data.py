"""Query results and drafts shared by the story tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from src.story.pulse import Pulse
from src.story.results import Result
from src.story.slides import Coverage

COVERAGE = Coverage(latest_month=date(2026, 10, 1), loaded_on=date(2026, 12, 15), insurers=146)

# One row, for totals.
TOTAL = Result(
    1,
    "Prêmio do mercado, 12 meses até out/26",
    "SELECT 1",
    [{"total": 389.2e9, "var": -0.0021, "alta": 0.041, "maior": True}],
)

# One row per quarter, in order.
QUARTERS = Result(
    2,
    "Sinistralidade de Danos por trimestre",
    "SELECT 2",
    [
        {"tri": "2025-10-01", "bruta": 0.449, "var": -0.012, "maior": False},
        {"tri": "2026-01-01", "bruta": 0.461, "var": 0.004, "maior": False},
        {"tri": "2026-04-01", "bruta": 0.458, "var": 0.009, "maior": False},
        {"tri": "2026-07-01", "bruta": 0.515, "var": 0.083, "maior": True},
    ],
)

# One row per line of business.
LINES = Result(
    3,
    "Variação do prêmio por linha",
    "SELECT 3",
    [
        {"linha": "Automóvel", "premio": 64.1e9, "var": 5.2e9, "cresc": 0.088, "sin": 0.58},
        {"linha": "Pessoas", "premio": 80.4e9, "var": 6.1e9, "cresc": 0.082, "sin": 0.27},
        {"linha": "VGBL", "premio": 135.3e9, "var": -12.4e9, "cresc": -0.084, "sin": 0.01},
    ],
)

# One row per line and group.
SHARES = Result(
    4,
    "Prêmio por linha e grupo",
    "SELECT 4",
    [
        {"linha": linha, "marca": marca, "premio": premio * 1e9, "tri": tri}
        for linha, marca, premio, tri in (
            ("Automóvel", "Porto", 16.0, "2026-04-01"),
            ("Automóvel", "HDI/Yelum", 10.0, "2026-07-01"),
            ("Automóvel", "Tokio Marine", 9.0, "2026-10-01"),
            ("Vida", "Bradesco", 8.0, "2026-04-01"),
            ("Vida", "Prudential", 7.0, "2026-07-01"),
            ("Vida", "Outros", 20.0, "2026-10-01"),
            ("Rural", "Brasilseg", 6.0, "2026-04-01"),
            ("Rural", "Mapfre", 0.2, "2026-07-01"),
            ("Aeronáutico", "Mapfre", 0.5, "2026-04-01"),
        )
    ],
)

EMPTY = Result(5, "Nada", "SELECT 5", [])

RESULTS = {result.number: result for result in (TOTAL, QUARTERS, LINES, SHARES, EMPTY)}


def slide(**changes: Any) -> dict[str, Any]:
    """A slide that passes, with some fields replaced."""
    return {
        "section": "Sinistralidade",
        "title": "A sinistralidade de Danos subiu {q2[last].var:pp1} em um ano, para "
        "{q2[last].bruta:pct1}, a maior da série",
        "exhibits": [
            {
                "title": "Sinistralidade bruta de Danos",
                "unit": "% do prêmio ganho, por trimestre",
                "chart": {
                    "kind": "line",
                    "query": 2,
                    "names": "tri",
                    "names_format": "tri",
                    "format": "pct1",
                    "series": [{"column": "bruta", "name": "Danos"}],
                    "callouts": [{"series": "Danos", "at": "3T26"}],
                },
            }
        ],
        "panel": {
            "title": "O que explica",
            "items": [
                {"heading": "A base é normal", "text": "O 4T25 marcou {q2[first].bruta:pct1}."},
                {"heading": "Automóvel pesa mais", "text": "São {q3[Automóvel].premio:bi1}."},
            ],
        },
        "checks": [{"claim": "a maior da série", "test": "q2[last].maior"}],
        **changes,
    }


def closing(**changes: Any) -> dict[str, Any]:
    """A closing that passes, with some fields replaced."""
    return {
        "title": "O mercado parou de crescer e o custo do seguro de Danos subiu",
        "blocks": [
            {
                "number": "{q1.var:pct1}",
                "heading": "Prêmio em 12 meses, a {q1.total:bi1}",
                "text": "O VGBL encolheu e o resto cresceu.",
            },
            {
                "number": "{q2[last].bruta:pct1}",
                "heading": "Sinistralidade de Danos no 3T26",
                "text": "Um ano antes, o avanço era menor.",
                "color": "alert",
            },
            {
                "number": "{q3[Automóvel].premio:bi1}",
                "heading": "Prêmio de Automóvel",
                "text": "É a segunda maior linha de Danos e Pessoas.",
            },
        ],
        "checks": [{"claim": "parou de crescer", "test": "q1.var < 0.005"}],
        "cover": {
            "query": 4,
            "column": "premio",
            "caption": "prêmio por linha e grupo",
        },
        "questions": ["Quanto da alta é preço?", "O VGBL volta a crescer?"],
        **changes,
    }


def chart_slide(chart: dict[str, Any], unit: str, **changes: Any) -> dict[str, Any]:
    """The same slide around another chart, without the panel."""
    exhibit = {"title": "O que o gráfico mostra", "unit": unit, "chart": chart}
    return slide(exhibits=[exhibit], panel=None, **changes)


# --- the pulse ---


def line(name: str, **changes: Any) -> dict[str, Any]:
    """A line of business close to its normal."""
    return {
        "linha": name,
        "premio_12m": 64.3e9,
        "variacao_12m": 0.059,
        "valor_crescimento": 0.039,
        "normal_crescimento": 0.052,
        "alerta_crescimento": False,
        "valor_sinistralidade": 0.625,
        "normal_sinistralidade": 0.597,
        "alerta_sinistralidade": False,
        "valor_comissao": 0.22,
        "normal_comissao": 0.21,
        "alerta_comissao": False,
        **changes,
    }


def alert(name: str, **changes: Any) -> dict[str, Any]:
    return {
        "linha": name,
        "indicador": "sinistralidade",
        "valor": 2.03,
        "normal": 0.657,
        "desvios": 6.1,
        "impacto": 967e6,
        "meses_em_alerta": 3,
        "principal_grupo": "Atradius",
        "parte_do_grupo": 0.37,
        **changes,
    }


def pulse(lines: Sequence[dict[str, Any]], *alerts: dict[str, Any]) -> Pulse:
    return Pulse(
        Result(1, "Pulso: cada linha", "SELECT 1", lines),
        Result(2, "Pulso: alertas", "SELECT 2", alerts),
    )


PULSE = pulse(
    [
        line("Automóvel"),
        line("Crédito", valor_sinistralidade=2.03, alerta_sinistralidade=True),
    ],
    alert("Crédito"),
)
