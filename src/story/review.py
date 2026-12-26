"""What an independent reader found in the deck, and what is still open.

The code proves that each number came from a query. It can't tell that the
query compared a group before and after a merger, or that a cause was guessed.
That is what the review is for.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

from pydantic import Field, ValidationError

from src.deck.spec import Model
from src.story.slides import explain

SUMMARY = 0  # the summary goes by this number; slides go by their position


class Finding(Model):
    kind: Literal["fusão", "base", "causa", "exagero", "número", "visual", "linguagem"]
    severity: Literal["grave", "ajuste"] = Field(
        description="grave: a reader would be misled, or can't read it. ajuste: better if changed"
    )
    problem: str = Field(description="what is wrong, quoting the words or the figure")
    evidence: str = Field(description="what shows it: your query's result, the SQL, the image")
    fix: str = Field(description="what would solve it")


class SlideReview(Model):
    slide: int = Field(description="number of the slide; 0 is the summary")
    findings: tuple[Finding, ...] = Field(default=(), description="empty if the slide is good")


class Review(Model):
    slides: tuple[SlideReview, ...] = Field(min_length=1, description="one for every slide asked")

    def findings(self, severity: str | None = None) -> dict[int, tuple[Finding, ...]]:
        """What was found, by slide. Good slides are left out."""
        kept = {
            item.slide: tuple(f for f in item.findings if severity in (None, f.severity))
            for item in self.slides
        }
        return {slide: found for slide, found in kept.items() if found}


def read_review(raw: Mapping[str, Any], asked: Iterable[int]) -> tuple[Review | None, list[str]]:
    """The review, or what its author has to fix."""
    try:
        review = Review.model_validate(raw)
    except ValidationError as error:
        return None, explain(error)
    given = [item.slide for item in review.slides]
    expected = set(asked)
    problems = [
        *(f"slide {n}: missing" for n in sorted(expected - set(given))),
        *(f"slide {n}: wasn't sent for review" for n in sorted(set(given) - expected)),
        *(f"slide {n}: reviewed twice" for n in sorted({n for n in given if given.count(n) > 1})),
    ]
    return (None if problems else review), problems


def write_findings(findings: Mapping[int, Sequence[Finding]]) -> str:
    """The findings as the author of the deck reads them."""
    parts = []
    for slide, found in sorted(findings.items()):
        name = "Summary (close_deck)" if slide == SUMMARY else f"Slide {slide}"
        lines = [
            f"- **{f.severity}, {f.kind}**: {f.problem}\n"
            f"  Evidence: {f.evidence}\n"
            f"  Suggestion: {f.fix}"
            for f in found
        ]
        parts.append("\n".join([f"### {name}", *lines]))
    return "\n\n".join(parts)
