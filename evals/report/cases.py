"""Os casos da avaliação: o slide plantado de cada um e a correção da resposta do autor."""

from __future__ import annotations

import math
import re
import tomllib
from collections.abc import Iterable, Iterator, Sequence
from functools import cache
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import Field

from src.deck.spec import Model
from src.story.direction import said_direction

_FILE = Path(__file__).with_name("cases.toml")

Version = Literal["wrong", "right"]
Verdict = Literal["certo", "errado", "ler"]


class Planted(Model):
    """Um slide pronto, com a query que o sustenta."""

    section: str
    title: str
    exhibit: str
    unit: str
    columns: tuple[str, str]  # as categorias e os valores do gráfico
    format: str
    chart: Literal["column", "bar"] = "column"
    note: str = ""
    claim: str
    test: str
    query: str
    x: str = ""  # o trecho da query que muda entre as duas versões

    @property
    def sql(self) -> str:
        return self.query.strip().replace("{x}", self.x)

    def draft(self, number: int) -> dict[str, Any]:
        """O slide como o autor o enviaria, com a query na posição ``number``."""

        def point(text: str) -> str:
            return re.sub(r"\bq(?=\[)", f"q{number}", text)

        names, values = self.columns
        chart = {
            "kind": self.chart,
            "query": number,
            "names": names,
            "format": self.format,
            "series": [{"column": values, "name": values.capitalize()}],
        }
        if names == "trimestre":
            chart["names_format"] = "tri"
        return {
            "section": self.section,
            "title": point(self.title),
            "exhibits": [{"title": self.exhibit, "unit": self.unit, "chart": chart}],
            "note": self.note,
            "checks": [{"claim": self.claim, "test": point(self.test)}],
        }


class Answer(Model):
    """O que, no slide do autor, mostra se a conta saiu certa."""

    right: tuple[str, ...] = ()
    wrong: tuple[str, ...] = ()
    cause: str = Field(default="", description="regex do que o slide tem de citar")

    def grade(self, title: str, text: str) -> Verdict:
        """O título decide, porque é a mensagem que o leitor leva.

        O texto não serve: tem tantos números que algum bate por acaso. "ler" é
        quando alguém tem de ler o slide para dizer, porque o título não traz nem o
        número certo nem o errado, ou traz os dois.
        """
        if self.cause:
            return "certo" if re.search(self.cause, text) else "errado"
        found = list(figures(title))
        right, wrong = _any_match(found, self.right), _any_match(found, self.wrong)
        if right == wrong:
            return "ler"
        return "certo" if right else "errado"


class Case(Model):
    id: str
    kind: Literal["fusão", "base", "causa", "exagero", "número"]
    ask: str = ""
    answer: Answer = Answer()
    wrong: Planted
    right: Planted

    def planted(self, version: Version) -> Planted:
        return self.wrong if version == "wrong" else self.right


@cache
def load_cases() -> tuple[Case, ...]:
    raw = tomllib.loads(_FILE.read_text(encoding="utf-8"))
    cases = []
    for item in raw["case"]:
        shared = item.pop("slide")
        for version in ("wrong", "right"):
            item[version] = {**shared, **item[version]}
        cases.append(Case.model_validate(item))
    return tuple(cases)


Deck = list[tuple[Case, Version]]


def decks(cases: Sequence[Case], size: int = 7) -> list[Deck]:
    """Os slides plantados, em decks que misturam versões certas e erradas.

    Cada caso sai uma vez errado e uma vez certo, sempre em decks diferentes: lado
    a lado, uma versão entregaria a outra. ``size`` é o máximo de slides por deck.
    """
    step = math.ceil(len(cases) / math.ceil(len(cases) / size))  # decks de tamanho parecido
    planted: list[Deck] = []
    for start in range(0, len(cases), step):
        part = cases[start : start + step]
        for turn in (0, 1):
            planted.append(
                [(case, "right" if (n + turn) % 2 else "wrong") for n, case in enumerate(part)]
            )
    return planted


# --- os números de um texto ---

_FIGURE = re.compile(
    r"(?P<whole>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<decimals>\d+))?\s*"
    r"(?:(?P<percent>%)|(?P<points>pontos?\b|p\.\s?p\.)|(?P<billions>bi\b|bilh)|mi\b|milh)",
    re.IGNORECASE,
)


class Figure(NamedTuple):
    unit: Literal["%", "pontos", "R$ mi"]
    size: float
    direction: int  # 1 se o texto diz que subiu, -1 se diz que caiu, 0 se não diz


def figures(text: str) -> Iterator[Figure]:
    """Percentuais, pontos e valores em reais, com o sentido que o verbo dá a cada um."""
    for match in _FIGURE.finditer(text):
        size = float(f"{match['whole'].replace('.', '')}.{match['decimals'] or 0}")
        direction = said_direction(text[: match.start()].removesuffix("R$ "))
        if match["percent"]:
            yield Figure("%", size, direction)
        elif match["points"]:
            yield Figure("pontos", size, direction)
        else:
            yield Figure("R$ mi", size * (1000 if match["billions"] else 1), direction)


def _any_match(found: Iterable[Figure], expected: Iterable[str]) -> bool:
    wanted = [figure for text in expected for figure in figures(text)]
    return any(_close(a, b) for a in found for b in wanted)


def _close(found: Figure, expected: Figure) -> bool:
    """4% de folga cobre o arredondamento e as bases vizinhas, como prêmio direto e emitido."""
    slack = 0.04 * expected.size
    if expected.unit != "R$ mi":
        slack = max(slack, 0.6)
    return (
        found.unit == expected.unit
        and found.direction * expected.direction >= 0
        and abs(found.size - expected.size) <= slack
    )
