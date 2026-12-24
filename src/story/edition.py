"""Which edition to publish: a full deck for a new month, a short one otherwise."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from src.story.slides import Coverage


@dataclass(frozen=True)
class Edition:
    name: str
    slides: tuple[int, int]  # content slides the agent writes, at least and at most
    budget: float  # share of the cost cap


FULL = Edition("completa", slides=(5, 9), budget=1.0)
SHORT = Edition("curta", slides=(2, 3), budget=0.5)
EDITIONS = {edition.name: edition for edition in (FULL, SHORT)}


def plan_edition(manifest: Mapping[str, Any], coverage: Coverage, today: date) -> Edition | None:
    """The edition this run owes the reader; None if one already went out today.

    SUSEP publishes about once a month. The Monday that brings a new month gets
    the full deck, right after the ingestion; when the weekly schedule fires
    later that same day there is nothing left to say.
    """
    reports = manifest.get("reports", [])
    month = f"{coverage.latest_month:%Y-%m}"
    if not any(e.get("edition") == FULL.name and e.get("period") == month for e in reports):
        return FULL
    if any(entry.get("date") == today.isoformat() for entry in reports):
        return None
    return SHORT
