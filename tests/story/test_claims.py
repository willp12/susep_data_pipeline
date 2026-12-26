import pytest

from src.story.claims import Check, run_check
from src.story.results import Reader
from tests.story._data import RESULTS


def _run(test: str) -> tuple[bool, list[str]]:
    reader = Reader(RESULTS)
    return run_check(Check(claim="a afirmação", test=test), reader), reader.problems


@pytest.mark.parametrize(
    "test",
    [
        "q2[last].maior",
        "q2[last].bruta > q2[first].bruta",
        "q3[VGBL].var < 0 and q3[Pessoas].var > 0",
        "abs(q3[VGBL].var) > 2 * q3[Automóvel].var",
        "round(q2[last].bruta, 2) = 0.52",  # a single = is what people write
        "q4[Vida|Bradesco].marca == 'Bradesco'",
        "0.4 < q2[last].bruta < 0.6",
        "not (q3[VGBL].var > 0)",
        "max(q3[Pessoas].var, q3[Automóvel].var) == q3[Pessoas].var",
    ],
)
def test_a_true_claim_passes(test: str) -> None:
    assert _run(test) == (True, [])


def test_a_false_claim_shows_the_values() -> None:
    holds, problems = _run("q2[last].bruta < q2[first].bruta")
    assert not holds
    assert "is FALSE" in problems[0]
    assert "q2[last].bruta = 0.515" in problems[0]


@pytest.mark.parametrize(
    ("test", "complaint"),
    [
        ("1 < 2", "doesn't look at any query cell"),
        ("q1.total", "instead of true or false"),
        ("q1.total >", "SyntaxError"),
        ("q1.total > q4[Vida|Bradesco].marca", "TypeError"),
        ("q1.total / 0 > 1", "ZeroDivisionError"),
        ("q1.soma > 1", "no column soma"),
        ("__import__('os').getcwd() == q1.total", "something it can't"),
        ("(lambda: q1.maior)()", "something it can't"),
        ("q1.total.real > 0", "something it can't"),
    ],
)
def test_a_broken_test_is_refused(test: str, complaint: str) -> None:
    holds, problems = _run(test)
    assert not holds
    assert complaint in problems[0]
