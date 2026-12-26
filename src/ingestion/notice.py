"""The e-mail about a load: what failed, what to look at, or that a new month arrived.

Most weeks have none of these, and no e-mail: SUSEP regenerates its file every
Monday, usually with the same months.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from src.state.marts_build import MartsData

_SHOW_ROWS = "uv run dbt show --select NOME_DO_TESTE --project-dir dbt --profiles-dir dbt"


@dataclass
class Outcome:
    """What a run did."""

    before: MartsData | None = None  # what the marts had when it began
    after: MartsData | None = None  # and once rebuilt; None if they weren't
    half_built: bool = False  # dbt began to rebuild them and failed
    problems: list[str] = field(default_factory=list)
    warnings: dict[str, int] = field(default_factory=dict)  # dbt test -> rows it found

    @property
    def new_month(self) -> bool:
        if not self.after:
            return False
        return not self.before or self.after.month > self.before.month


def write_notice(outcome: Outcome, log_url: str = "") -> tuple[str, str] | None:
    """Subject and text, or None if there is nothing that a person should know."""
    data = outcome.after or outcome.before
    count = len(outcome.warnings)
    with_warnings = f", com {count} {'aviso' if count == 1 else 'avisos'}" if count else ""
    paragraphs = []
    if outcome.problems:
        subject = "problema na carga de dados"
        paragraphs.append(f"O que deu errado:\n{_listed(outcome.problems)}")
        if outcome.half_built:
            paragraphs.append(
                "O dbt parou no meio. Se os marts ficaram com partes de duas cargas, "
                "o relatório não sai até uma carga terminar bem."
            )
        elif data:
            paragraphs.append(
                f"Os relatórios estão com dados até {data.month:%m/%Y}, "
                f"carregados em {data.loaded_on:%d/%m/%Y}."
            )
        paragraphs.append(
            "A carga roda de novo sozinha na próxima data agendada e retoma de onde parou."
        )
    elif data and outcome.new_month:
        subject = f"dados de {data.month:%m/%Y} carregados{with_warnings}"
        paragraphs.append(
            f"Os dados de {data.month:%m/%Y} já estão no BigQuery. "
            "O relatório completo sai em seguida."
        )
    elif outcome.warnings:
        subject = f"dados carregados{with_warnings}"
    else:
        return None

    if outcome.warnings:
        found = [
            f"{test}: {rows} {'linha' if rows == 1 else 'linhas'}"
            for test, rows in outcome.warnings.items()
        ]
        paragraphs.append(
            f"Testes do dbt que pedem atenção, sem impedir a carga:\n{_listed(found)}\n"
            f"Para ver as linhas: {_SHOW_ROWS}"
        )
    if log_url:
        paragraphs.append(f"Detalhes: {log_url}")
    return f"SUSEP SES: {subject}", "\n\n".join(paragraphs)


def _listed(items: Iterable[str]) -> str:
    return "\n".join(f"- {item}" for item in items)
