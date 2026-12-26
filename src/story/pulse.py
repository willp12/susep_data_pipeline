"""The market's pulse: one page, the same in every edition, written by code.

The mart ``fct_pulso`` knows what is normal for each line of business and what
is an alert. This page prints its latest month, with the alerts in red and the
largest ones in words. The writing agent gets the same rows, as leads.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.deck.spec import Cell, Column, ContentSlide, Exhibit, Fmt, Panel, PanelItem, Table
from src.deck.theme import Color
from src.story.formats import write_value
from src.story.results import Result, month_name
from src.story.slides import Coverage, Page, trace
from src.story.text import listed

# The rule itself is in the mart; a test keeps these words in step with it.
_NOTE = (
    "Normal: mediana, em cada linha, das 36 janelas de 3 meses anteriores. Em vermelho, os "
    "alertas: a 3 desvios ou mais do normal, com diferença de R$ 200 milhões ou mais. "
    "Crescimento: prêmio contra o dos mesmos 3 meses do ano anterior"
)
_MOST_NAMES = 4  # that fit in the title
_MOST_READINGS = 3  # that fit in the panel

_BILLIONS = Fmt(decimals=1)
_RATE = Fmt(decimals=1, suffix="%")
_CHANGE = Fmt(decimals=1, suffix="%", signed=True)

_Row = Mapping[str, Any]


@dataclass(frozen=True)
class Pulse:
    lines: Result  # one row per line of business: premium, rates and what is normal
    alerts: Result  # one row per alert, the largest amount first


def pulse_page(pulse: Pulse, coverage: Coverage) -> Page:
    month = month_name(coverage.latest_month)
    queries = (pulse.lines, pulse.alerts)
    readings = (*map(_alert, pulse.alerts.rows), _breadth(pulse.lines))
    slide = ContentSlide(
        tracker="Pulso do mercado",
        title=_title(pulse.alerts, month),
        source=coverage.source(_NOTE, [query.number for query in queries]),
        notes=trace(queries),
        exhibits=(
            Exhibit(
                title="Cada linha de negócio contra o que é normal para ela",
                unit="Prêmio em R$ bilhões e variação em 12 meses; demais colunas nos 3 meses "
                f"até {month}",
                visual=_table(pulse.lines),
            ),
        ),
        panel=Panel(title="O que chama atenção", items=readings[:_MOST_READINGS]),
    )
    return Page(slide, frozenset(query.number for query in queries))


def _title(alerts: Result, month: str) -> str:
    lines = list(dict.fromkeys(row["linha"] for row in alerts.rows))
    if not lines:
        return f"Nenhuma linha está fora do padrão em {month}"
    if len(lines) > 1:
        named = f": {listed(lines)}" if len(lines) <= _MOST_NAMES else ""
        return f"{len(lines)} linhas estão fora do padrão em {month}{named}"
    now, normal = _in_words(alerts.rows[0])
    who = f"A linha {lines[0]} está"
    if lines[0] == "Demais linhas":
        who = "As demais linhas, somadas, estão"
    return f"{who} fora do padrão em {month}: {now}, e o normal é {normal}"


def _table(lines: Result) -> Table:
    return Table(
        columns=(
            Column(title="Linha", width=1.86),
            Column(title="Prêmio", width=0.64, numeric=True),
            Column(title="Variação", width=0.75, numeric=True),
            Column(title="Crescimento", width=1.01, numeric=True),
            Column(title="Normal", width=0.69, numeric=True),
            Column(title="Sinistralidade", width=1.08, numeric=True),
            Column(title="Normal", width=0.69, numeric=True),
            Column(title="Comissão", width=0.83, numeric=True),
            Column(title="Normal", width=0.69, numeric=True),
        ),
        rows=tuple(
            (
                f"**{row['linha']}**",
                _BILLIONS(row["premio_12m"] / 1e9),
                _percent(row["variacao_12m"], _CHANGE),
                *_against_normal(row, "crescimento", _CHANGE),
                *_against_normal(row, "sinistralidade", _RATE),
                *_against_normal(row, "comissao", _RATE),
            )
            for row in lines.rows
        ),
    )


def _against_normal(row: _Row, name: str, fmt: Fmt) -> tuple[Cell | str, Cell]:
    value = _percent(row[f"valor_{name}"], fmt)
    normal = Cell(text=_percent(row[f"normal_{name}"], fmt), color=Color.MUTED)
    return Cell(text=f"**{value}**", fill=Color.ALERT) if row[f"alerta_{name}"] else value, normal


def _percent(value: float | None, fmt: Fmt = _RATE) -> str:
    return "–" if value is None else fmt(value * 100)


def _alert(row: _Row) -> PanelItem:
    now, normal = _in_words(row)
    amount = write_value(row["impacto"], "abs rs", "impacto")
    side = "a mais" if row["impacto"] > 0 else "a menos"
    share = round(row["parte_do_grupo"] * 100)
    part = f"{share}% deles" if share < 100 else "todos"
    months = row["meses_em_alerta"]
    since = "Alerta novo" if months == 1 else f"{months}º mês seguido em alerta"
    return PanelItem(
        heading=f"{row['linha']}: {now}",
        text=f"O normal é {normal}. São {amount} {side} em 3 meses, {part} em "
        f"{row['principal_grupo']}. {since}.",
    )


def _breadth(lines: Result) -> PanelItem:
    """Whether the whole market leans to one side, which no single alert shows."""
    slower = _count(lines, "crescimento", above=False)
    claims = _count(lines, "sinistralidade", above=True)
    commission = _count(lines, "comissao", above=True)
    return PanelItem(
        heading="No conjunto das linhas",
        text=f"O prêmio cresce menos que o normal em {slower}. A sinistralidade está acima do "
        f"normal em {claims}, e a comissão, em {commission}.",
    )


def _count(lines: Result, name: str, *, above: bool) -> str:
    known = [r for r in lines.rows if r[f"valor_{name}"] is not None]
    found = sum((r[f"valor_{name}"] > r[f"normal_{name}"]) == above for r in known)
    return {0: "nenhuma", len(known): "todas"}.get(found, f"{found} de {len(known)}")


def _in_words(alert: _Row) -> tuple[str, str]:
    """Where the rate is, and what is normal."""
    value, normal = alert["valor"], alert["normal"]
    if alert["indicador"] == "crescimento":
        return f"{_move(value)} no prêmio", _move(normal)
    name = {"sinistralidade": "sinistralidade", "comissao": "comissão"}[alert["indicador"]]
    return f"{name} de {_percent(value)}", _percent(normal)


def _move(change: float) -> str:
    return f"{'queda' if change < 0 else 'alta'} de {_percent(abs(change))}"
