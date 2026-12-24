"""Write the files of one edition: PowerPoint, PDF, text, data and SQL.

They land in `reports/` first. The GCS bucket is the source of truth (see
``publisher``), and the local copies are what saves the run if the upload fails.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import structlog

from src.agent.publisher import ARTIFACTS
from src.deck.builder import build_deck
from src.deck.render import RenderError, to_pdf
from src.deck.spec import Deck

log = structlog.get_logger(__name__)


def render_report(stem: str, body: str, facts: Mapping[str, Any]) -> str:
    """The text version of the edition, with what is known about the run on top."""
    known = {"date": stem[:10], **facts, "generated_by": "susep-insights-agent"}
    lines = [f"{key}: {'null' if value is None else value}" for key, value in known.items()]
    return "\n".join(["---", *lines, "---", "", f"# Insights SUSEP SES — {stem}", "", body, ""])


def write_edition(
    folder: Path,
    stem: str,
    *,
    deck: Deck,
    record: Mapping[str, Any],
    report: str,
    queries: str,
    log_lines: list[str],
) -> dict[str, Path]:
    """Write everything to ``folder``. Returns the files by their manifest key."""
    folder.mkdir(parents=True, exist_ok=True)
    texts = {
        "report_path": report,
        "queries_path": queries,
        "deck_path": json.dumps(record, ensure_ascii=False, indent=1),
        "log_path": "".join(f"{line}\n" for line in log_lines),
    }
    files = {key: _local(folder, stem, key) for key in texts}
    for key, text in texts.items():
        files[key].write_text(text, encoding="utf-8", newline="\n")

    pptx = _local(folder, stem, "pptx_path")
    if problems := build_deck(deck, pptx):
        # The agent's slides were measured one by one, so this is one of ours.
        log.warning("agent.deck.overflow", problems=problems)
    files["pptx_path"] = pptx
    try:
        files["pdf_path"] = to_pdf(pptx)
    except RenderError as error:
        # The PowerPoint is there: a missing PDF is no reason to lose the edition.
        log.error("agent.deck.no_pdf", error=str(error))
    return files


def _local(folder: Path, stem: str, artifact: str) -> Path:
    return folder / f"{stem}{ARTIFACTS[artifact][1]}"
