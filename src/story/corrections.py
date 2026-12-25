"""Corrections to editions already published.

Past editions are never rewritten. What a person found goes in
``corrections.toml`` and on a page of the next edition; what an agent finds goes
on the slide that proves it (see ``retractions``) and in the manifest. Every
agent reads both lists, because the titles of the old editions are in its
history and would mislead it again.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import Field

from src.deck.spec import Cell, Column, ContentSlide, Exhibit, Model, Table
from src.deck.theme import Color
from src.story.slides import Coverage, Page

_FILE = Path(__file__).with_name("corrections.toml")


class Correction(Model):
    topic: str
    said: str = Field(description="what was published")
    shown: str = Field(description="what the data show")
    why: str
    editions: tuple[str, ...] = Field(min_length=1, description="stems, e.g. 2026-12-21")


class Batch(Model):
    """Corrections that go out together, on one page."""

    id: str
    title: str
    note: str = ""
    method: str
    items: tuple[Correction, ...] = Field(min_length=1, max_length=12)

    @property
    def editions(self) -> int:
        return len({stem for item in self.items for stem in item.editions})


@cache
def load_batches() -> tuple[Batch, ...]:
    raw = tomllib.loads(_FILE.read_text(encoding="utf-8"))
    return tuple(Batch.model_validate(batch) for batch in raw["batch"])


def pending_batches(manifest: Mapping[str, Any]) -> tuple[Batch, ...]:
    """Batches no published edition has carried yet."""
    printed = {name for entry in manifest.get("reports", []) for name in _printed(entry)}
    return tuple(batch for batch in load_batches() if batch.id not in printed)


def _printed(entry: Mapping[str, Any]) -> Iterable[str]:
    return entry.get("corrections") or ()


def corrections_page(batch: Batch, coverage: Coverage) -> Page:
    slide = ContentSlide(
        tracker="Correções",
        title=batch.title.format(editions=batch.editions),
        source=coverage.source(batch.note),
        notes=f"Como os números foram refeitos\n\n{batch.method.strip()}",
        exhibits=(
            Exhibit(
                title="O que publicamos e o que os dados mostram",
                visual=Table(
                    columns=(
                        Column(title="Tema", width=2.25),
                        Column(title="Publicamos", width=2.05),
                        Column(title="Correto", width=2.2),
                        Column(title="O que houve", width=4.3),
                        Column(title="Edições", width=2.35),
                    ),
                    rows=tuple(
                        (
                            f"**{item.topic}**",
                            item.said,
                            Cell(text=f"**{item.shown}**", color=Color.PRIMARY),
                            item.why,
                            _days(item.editions),
                        )
                        for item in batch.items
                    ),
                ),
            ),
        ),
    )
    return Page(slide, frozenset())


def _days(stems: Iterable[str]) -> str:
    days = (date.fromisoformat(stem[:10]) for stem in stems)
    return ", ".join(dict.fromkeys(f"{day:%d/%m}" for day in days))


def render_corrections(manifest: Mapping[str, Any]) -> str:
    """Everything known to be wrong, for the system prompts."""
    found_by_people = [
        f"- {item.topic}: foi publicado “{item.said}”; o correto é {item.shown}. {item.why}. "
        f"(edições {', '.join(item.editions)})"
        for batch in load_batches()
        for item in batch.items
    ]
    found_by_agents = [
        f"- A edição {item['edition']} publicou “{item['said']}”. "
        f"A {entry['stem']} corrigiu: {item['shown']}."
        for entry in manifest.get("reports", [])
        for item in entry.get("retractions") or ()
    ]
    return "\n".join([*found_by_people, *found_by_agents])
