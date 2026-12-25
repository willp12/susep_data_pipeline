"""What the fake models do in a run, and what comes out of it."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import src.agent.main as main
from src.story.mail import Mail
from tests.agent._fakes import FakeStore, Script, Tools, Turn
from tests.story._data import chart_slide, closing, slide


async def call(tools: Tools, name: str, **arguments: Any) -> str:
    """Use a tool that has to work. Scripts call the author's own queries q1, q2..."""
    answer = await tools[name](_after_the_pulse(arguments))
    assert "is_error" not in answer, answer
    text: str = answer["content"][0]["text"]
    return text


def _after_the_pulse(draft: Any) -> Any:
    """The same references, as the run numbers them: two queries went before."""
    match draft:
        case dict():
            return {k: v + 2 if k == "query" else _after_the_pulse(v) for k, v in draft.items()}
        case list():
            return [_after_the_pulse(value) for value in draft]
        case str():
            return re.sub(r"\bq(\d+)", lambda found: f"q{int(found[1]) + 2}", draft)
    return draft


# --- the author ---


async def queries(tools: Tools, message: str = "") -> None:
    for number in (1, 2, 3, 4):
        await call(tools, "run_sql", sql=f"SELECT {number}", purpose=f"query {number}")


async def open_deck(tools: Tools, message: str = "") -> None:
    """Two slides, and no summary yet."""
    await queries(tools)
    await call(tools, "submit_slide", position=1, slide=slide())
    await call(tools, "submit_slide", position=2, slide=waterfall())


async def whole_deck(tools: Tools, message: str = "") -> None:
    await open_deck(tools)
    await call(tools, "close_deck", closing=closing())


def waterfall(**changes: Any) -> dict[str, Any]:
    chart = {"kind": "waterfall", "query": 3, "names": "linha", "value": "var", "format": "+bi1"}
    title = "O VGBL tirou {q3[VGBL].var:abs bi1} do mercado"
    return chart_slide(
        chart, "R$ bilhões, 12 meses", **{"section": "Mercado", "title": title, **changes}
    )


# --- the reviewer ---


def finding(severity: str = "grave", problem: str = "a queda é uma fusão") -> dict[str, str]:
    evidence, fix = "a query mostra a carteira em outra seguradora", "compare pro forma"
    return {
        "kind": "fusão",
        "severity": severity,
        "problem": problem,
        "evidence": evidence,
        "fix": fix,
    }


def finds(findings: Mapping[int, dict[str, str]]) -> Turn:
    """Hand in a review of exactly the slides that were asked for."""

    async def review(tools: Tools, message: str) -> None:
        slides = [
            {"slide": n, "findings": [findings[n]] if n in findings else []} for n in asked(message)
        ]
        await call(tools, "submit_review", review={"slides": slides})

    return review


def asked(message: str) -> list[int]:
    return [int(number) for number in re.findall(r"\d+", message.rsplit("for slides", 1)[1])]


# --- the run ---


class Harness:
    """What goes in and out of a run."""

    def __init__(self) -> None:
        self.store = FakeStore()
        self.emails: list[tuple[Mail, list[Path]]] = []
        self.author = Script(whole_deck, cost_usd=0.5)
        self.reviewer = Script(finds({}), cost_usd=0.2)

    def run(self, **arguments: Any) -> dict[str, Any]:
        return asyncio.run(main.run_agent(**{"edition": "curta", **arguments}))

    @property
    def entry(self) -> dict[str, Any]:
        """The last edition in the manifest."""
        entry: dict[str, Any] = self.store.load_manifest()["reports"][-1]
        return entry

    @property
    def text(self) -> str:
        return self.store.download_text(self.entry["report_path"])

    @property
    def record(self) -> dict[str, Any]:
        record: dict[str, Any] = json.loads(self.store.objects[self.entry["deck_path"]])
        return record
