"""The last page: which query is behind each page, and what the terms mean."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from textwrap import shorten

from src.deck.spec import Column, ContentSlide, Exhibit, Panel, PanelItem, Table
from src.story.results import Result, month_name
from src.story.slides import Coverage, Page

_MOST_ROWS = 14


def method_page(
    pages: Mapping[int, Page],
    results: Mapping[int, Result],
    coverage: Coverage,
    review: str = "",
) -> ContentSlide:
    """``pages`` maps the number printed on each slide to its content; ``review``
    says how the deck was reviewed."""
    used: dict[int, list[int]] = {}
    for number, page in pages.items():
        for query in page.queries:
            used.setdefault(query, []).append(number)
    tested = sum(len(page.checks) for page in pages.values())
    return ContentSlide(
        tracker="Metodologia e rastreabilidade",
        title=f"Cada número aponta para uma query, e {tested} afirmações passaram por testes "
        "automáticos na geração",
        source=coverage.source(
            f"{coverage.insurers} seguradoras com prêmio nos 12 meses até "
            f"{month_name(coverage.latest_month)}. O SQL completo de cada query está nas "
            "anotações do slide correspondente"
        ),
        exhibits=(
            Exhibit(
                title="Queries usadas",
                visual=Table(
                    columns=(
                        Column(title="Query", width=0.65),
                        Column(title="O que traz", width=4.8),
                        Column(title="Linhas", width=0.7, numeric=True),
                        Column(title="Páginas", width=1.3, numeric=True),
                    ),
                    rows=_rows(used, results),
                ),
            ),
        ),
        panel=Panel(title="Definições", items=_definitions(review)),
    )


def _rows(
    used: Mapping[int, Sequence[int]], results: Mapping[int, Result]
) -> tuple[tuple[str, ...], ...]:
    rows = [
        (
            str(query),
            shorten(results[query].purpose or "Consulta de apoio", 72, placeholder="…"),
            f"{len(results[query].rows):,}".replace(",", "."),
            ", ".join(str(number) for number in used[query]),
        )
        for query in sorted(used)
    ]
    if len(rows) > _MOST_ROWS:
        left = len(rows) - _MOST_ROWS + 1
        rows = [*rows[: _MOST_ROWS - 1], ("", f"Outras {left}, no apêndice de SQL", "", "")]
    return tuple(rows)


def _definitions(review: str) -> tuple[PanelItem, ...]:
    reviewed = (PanelItem(heading="Revisão independente", text=review),) if review else ()
    return (
        *reviewed,
        PanelItem(
            heading="Prêmio emitido",
            text="Prêmio de seguros mais prêmio em regime de capitalização.",
        ),
        PanelItem(heading="Sinistralidade bruta", text="Sinistro ocorrido ÷ prêmio ganho."),
        PanelItem(
            heading="Comissão",
            text="Despesa comercial ÷ (prêmio ganho + prêmio em regime de capitalização).",
        ),
        PanelItem(
            heading="Pro forma",
            text="Grupo atual aplicado a toda a série, com carteiras migradas somadas à sucessora.",
        ),
    )
