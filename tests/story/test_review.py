from typing import Any

from src.story.review import read_review, write_findings

GRAVE = {
    "kind": "fusão",
    "severity": "grave",
    "problem": "“+519%” é a incorporação da 05282 pela 04367",
    "evidence": "A 05282 para de emitir em nov/24, quando a 04367 dobra",
    "fix": "Compare por pro_forma_group: +19%",
}
SMALL = {**GRAVE, "kind": "linguagem", "severity": "ajuste", "problem": "“PSL” sem explicação"}


def _raw(findings: dict[int, list[dict[str, str]]]) -> dict[str, Any]:
    return {"slides": [{"slide": n, "findings": found} for n, found in findings.items()]}


def test_a_review_covers_every_slide_that_was_asked() -> None:
    review, problems = read_review(_raw({0: [], 1: [GRAVE, SMALL]}), asked=[0, 1])
    assert problems == []
    assert review is not None
    assert list(review.findings()) == [1]
    assert [finding.severity for finding in review.findings("grave")[1]] == ["grave"]


def test_a_review_with_gaps_goes_back() -> None:
    raw = _raw({1: [], 9: []})
    raw["slides"].append({"slide": 1, "findings": []})
    review, problems = read_review(raw, asked=[0, 1])
    assert review is None
    assert problems == [
        "slide 0: missing",
        "slide 9: wasn't sent for review",
        "slide 1: reviewed twice",
    ]


def test_a_finding_needs_its_evidence() -> None:
    review, problems = read_review(_raw({1: [{**GRAVE, "evidence": None}]}), asked=[1])
    assert review is None
    assert problems[0].startswith("slides.0.findings.0.evidence:")


def test_the_author_reads_each_finding_with_its_evidence() -> None:
    review, _ = read_review(_raw({2: [GRAVE], 0: [SMALL]}), asked=[0, 2])
    assert review is not None
    text = write_findings(review.findings())
    assert text.index("### Summary (close_deck)") < text.index("### Slide 2")
    assert "- **grave, fusão**: “+519%” é a incorporação" in text
    assert "  Evidence: A 05282 para de emitir em nov/24" in text
