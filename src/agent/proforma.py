"""Merger-aware context for the agents, read straight from the dbt seeds.

Two hand-maintained tables keep a merger from being read as growth:
``grupos_pro_forma.csv`` says which group holds each insurer's book today, and
``eventos_carteira.csv`` says what moved, when, and how we know. The marts use
them through dbt. The report and chat prompts read the files in the repo
instead, so the agent knows about an event as soon as it is merged, even
before the next dbt build.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_SEEDS_DIR = Path(__file__).resolve().parents[2] / "dbt" / "seeds"
GROUPS_CSV = _SEEDS_DIR / "grupos_pro_forma.csv"
EVENTS_CSV = _SEEDS_DIR / "eventos_carteira.csv"

_EVENT_LABELS = {
    "incorporacao": "incorporação",
    "aquisicao": "aquisição",
    "migracao_carteira": "migração de carteira",
    "reclassificacao_ramo": "troca de ramo",
    "anunciado": "anunciado, ainda sem efeito nos dados",
}


@dataclass(frozen=True)
class Insurer:
    """One row of grupos_pro_forma.csv."""

    entity_code: str
    name: str
    group: str
    note: str


@dataclass(frozen=True)
class PortfolioEvent:
    """One row of eventos_carteira.csv."""

    month: date
    event_type: str
    entity_code: str
    counterparty_code: str
    branch_codes: tuple[str, ...]
    in_pro_forma: bool
    description: str
    evidence: str
    source_url: str


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_insurers(path: Path = GROUPS_CSV) -> list[Insurer]:
    return [
        Insurer(
            entity_code=row["entity_code"],
            name=row["insurer"],
            group=row["pro_forma_group"],
            note=row["note"],
        )
        for row in _rows(path)
    ]


def load_events(path: Path = EVENTS_CSV) -> list[PortfolioEvent]:
    """Return the events, oldest first."""
    events = [
        PortfolioEvent(
            month=date.fromisoformat(row["event_month"]),
            event_type=row["event_type"],
            entity_code=row["entity_code"],
            counterparty_code=row["counterparty_code"],
            branch_codes=tuple(code for code in row["branch_codes"].split(";") if code),
            in_pro_forma=row["in_pro_forma"] == "true",
            description=row["description"],
            evidence=row["evidence"],
            source_url=row["source_url"],
        )
        for row in _rows(path)
    ]
    return sorted(events, key=lambda event: event.month)


def _event_line(event: PortfolioEvent) -> str:
    line = f"- {event.month:%Y-%m} ({_EVENT_LABELS[event.event_type]}): {event.description}."
    if event.event_type == "anunciado":
        return line
    if event.in_pro_forma:
        return f"{line} Neutralizado em `pro_forma_group`."
    return f"{line} **Não neutralizado: trate na conta ou avise no texto.**"


def render_portfolio_notes(
    insurers: list[Insurer] | None = None, events: list[PortfolioEvent] | None = None
) -> str:
    """Markdown for the system prompt: groups with several insurers, then events."""
    insurers = load_insurers() if insurers is None else insurers
    events = load_events() if events is None else events

    members: dict[str, list[Insurer]] = defaultdict(list)
    for insurer in insurers:
        members[insurer.group].append(insurer)

    lines = ["Grupos com mais de uma seguradora em `pro_forma_group`:", ""]
    lines += [
        f"- **{group}**: " + ", ".join(f"{m.name} ({m.entity_code})" for m in rows)
        for group, rows in sorted(members.items())
        if len(rows) > 1
    ]
    lines += ["", "Eventos que mudam as séries (o mês é o primeiro afetado):", ""]
    lines += [_event_line(event) for event in events]
    return "\n".join(lines)
