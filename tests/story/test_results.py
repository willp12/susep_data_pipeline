import pytest

from src.story.results import Reader, StoryError
from tests.story._data import QUARTERS, RESULTS, SHARES, TOTAL


@pytest.mark.parametrize(
    ("reference", "value"),
    [
        ("q1.total", 389.2e9),
        ("q3[Automóvel].premio", 64.1e9),
        ("q3[automóvel].premio", 64.1e9),  # case doesn't matter
        ("q2[3T26].bruta", 0.515),  # a date answers to the name it's printed with
        ("q2[jul/26].bruta", 0.515),
        ("q2[2026-07].bruta", 0.515),
        ("q2[last].bruta", 0.515),
        ("q2[first].bruta", 0.449),
        ("q4[Automóvel|Porto].premio", 16.0e9),
    ],
)
def test_a_reference_finds_its_cell(reference: str, value: float) -> None:
    assert Reader(RESULTS).value(reference) == value


@pytest.mark.parametrize(
    ("reference", "complaint"),
    [
        ("q9.total", "there is no q9; queries that worked: q1, q2, q3, q4, q5"),
        ("q1.soma", "q1 has no column soma; it has total, var, alta, maior"),
        ("q3.premio", "q3 has 3 rows, so say which one: q3[Automóvel]"),
        ("q3[Automovel].premio", "q3 has no row [Automovel]; try Automóvel"),
        ("q4[Vida].premio", "q4[Vida] matches 3 rows; add the next column"),
        ("q5.total", "q5 has no column total"),
        ("total", "is not a reference"),
    ],
)
def test_a_wrong_reference_says_how_to_fix_it(reference: str, complaint: str) -> None:
    with pytest.raises(StoryError) as error:
        Reader(RESULTS).value(reference)
    assert complaint in str(error.value)


def test_the_reader_remembers_the_queries_it_used() -> None:
    reader = Reader(RESULTS)
    reader.value("q1.total")
    reader.figure("q2[last].bruta")
    assert reader.used == {1, 2}


def test_only_numbers_count_as_figures() -> None:
    with pytest.raises(StoryError, match="not a number"):
        Reader(RESULTS).figure("q1.maior")
    with pytest.raises(StoryError, match="not a number"):
        Reader(RESULTS).figure("q4[Vida|Prudential].marca")


def test_a_result_lists_its_columns() -> None:
    assert TOTAL.columns == ["total", "var", "alta", "maior"]
    assert QUARTERS.column("bruta")[-1] == 0.515
    assert len(SHARES.rows) == 9
