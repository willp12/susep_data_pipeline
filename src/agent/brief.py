"""The system prompt of one run: the fixed part, the edition, and what came before."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from pathlib import Path
from typing import Any

from src.agent.glossary import build_glossary
from src.agent.history import build_history_digest, coverage_map, earlier_on
from src.agent.proforma import render_portfolio_notes
from src.agent.story_tools import preview
from src.story.corrections import Batch
from src.story.edition import Edition
from src.story.guide import GUIDE
from src.story.pulse import Pulse
from src.story.results import month_name
from src.story.slides import Coverage

_PROMPTS = Path(__file__).resolve().parent / "prompts"

_MODES = {
    "panorama": "",
    "deep-dive": (
        "This run is a **deep-dive**. Pick a question that an earlier edition left open and call "
        "`read_report` for that edition FIRST, for its exact numbers and SQL. Then go further "
        "with NEW queries: a finer cut, the driver behind it, a longer series, who is affected."
    ),
    "novo ângulo": (
        "This run takes a **new angle**: a question no edition has asked. Look in the map of what "
        "was covered for a line, a subject or a group left alone for long, and pick the one where "
        "most has changed. Whatever you pick, `search_reports` says what is already known about it."
    ),
}


def build_system_prompt(
    *,
    edition: Edition,
    mode: str,
    coverage: Coverage,
    today: date,
    manifest: Mapping[str, Any],
    pulse: Pulse,
    corrections: str,
    pending: Collection[Batch] = (),
) -> str:
    """``corrections`` are the errors of earlier editions; the ``pending`` ones go out on a page
    of this edition."""
    least, most = edition.slides
    facts = (
        f"Today is {today:%d/%m/%Y}. The data goes up to {month_name(coverage.latest_month)}, "
        f"loaded on {coverage.loaded_on:%d/%m/%Y}. This edition takes {least} to {most} slides."
    )
    page = " A page with them goes out in this edition; don't write one." if pending else ""
    lines, alerts = pulse.lines, pulse.alerts
    said = ""
    if alerts.rows:
        said = "\n\nWhat earlier editions said on the lines in alert:\n\n" + earlier_on(
            manifest, (row["linha"] for row in alerts.rows)
        )
    sections = {
        "How to write a slide": GUIDE,
        f"This edition: {edition.name}": "\n\n".join(
            filter(None, (facts, _read(edition.name), _MODES[mode]))
        ),
        "Pulso do mercado": (
            "Code adds a page with this table to the deck, so don't write one. Both queries have "
            f"already run, and your slides can point to them.\n\n`q{lines.number}`, every line "
            "of business: premium in 12 months, and the rates of the last 3 months next to what "
            f"is normal for that line.\n\n{preview(lines.rows)}\n\n`q{alerts.number}`, the "
            "alerts: rates far from normal, with a lot of money in the distance (`impacto`). The "
            f"rule is in the glossary, under `fct_pulso`.\n\n{preview(alerts.rows)}{said}"
        ),
        "Histórico de edições": (
            "Titles of the latest editions and the questions they left open. Move the analysis "
            "forward: a finding only comes back with a new month, a new cut or a cause.\n\n"
            f"{build_history_digest(manifest)}"
        ),
        "O que já foi coberto": (
            "Every edition so far, by its titles: how many named each line of business and each "
            "of the other subjects, and the last one that did. What came out before is known to "
            f"the readers, so never call it new or forgotten.\n\n{coverage_map(manifest)}"
        ),
        "Correções de edições anteriores": (
            "These findings were published and are WRONG, even if a title above still shows them. "
            f"Never build on them.{page}\n\n{corrections}"
        ),
        "Fusões e migrações de carteira": render_portfolio_notes(),
        "Glossário (dbt docs)": build_glossary(),
    }
    return "\n\n".join(
        [_read("system"), *(f"## {name}\n\n{text}" for name, text in sections.items())]
    )


def _read(name: str) -> str:
    return (_PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()
