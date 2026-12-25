import pytest

from src.story.formats import number_style, parse_style, write_value
from src.story.results import StoryError


@pytest.mark.parametrize(
    ("value", "code", "text"),
    [
        (389.2e9, "bi1", "R$ 389,2 bi"),
        (389.2e9, "bi", "R$ 389 bi"),
        (512.4e6, "mi", "R$ 512 mi"),
        (12.4e9, "rs", "R$ 12,4 bi"),
        (87.0e6, "rs", "R$ 87 mi"),
        (2.4e6, "rs", "R$ 2,4 mi"),
        (0.515, "pct1", "51,5%"),
        (0.0834, "+pct1", "+8,3%"),
        (-0.0834, "+pct1", "−8,3%"),
        (-0.0834, "abs pct1", "8,3%"),
        (0.083, "pp1", "8,3 pontos"),
        (0.012, "pp1", "1,2 ponto"),
        (-0.083, "abs pp0", "8 pontos"),
        (2.04, "x1", "2,0x"),
        (1234, "n", "1.234"),
        ("2026-10-01", "mes", "out/26"),
        ("2026-07-01", "tri", "3T26"),
        ("Porto", "txt", "Porto"),
        # Without a format: only what can't be misread.
        ("Porto", None, "Porto"),
        ("2026-10-01", None, "out/26"),
        (17, None, "17"),
    ],
)
def test_a_value_is_printed_in_its_unit(value: object, code: str | None, text: str) -> None:
    assert write_value(value, code, "q1.x").replace("\u00a0", " ") == text


@pytest.mark.parametrize(
    ("value", "code", "complaint"),
    [
        ([{"mes": "2026-07-01"}], None, "array or a struct"),
        ({"mes": "2026-07-01"}, "txt", "array or a struct"),
        (51.5, "pct1", "pct and pp take fractions"),  # already a percentage
        (0.515, None, "say how to print"),
        (4_000_000, "bi1", "use mi or rs"),  # would print as R$ 0,0 bi
        (None, "pct1", "is NULL"),
        (True, None, "true/false"),
        ("Porto", "bi1", "not a number"),
        (0.5, "mes", "not a date"),
        (0.5, "percent", "unknown format"),
        (0.5, "pct9", "unknown format"),
    ],
)
def test_a_value_that_would_mislead_is_refused(
    value: object, code: str | None, complaint: str
) -> None:
    with pytest.raises(StoryError, match=complaint):
        write_value(value, code, "q1.x")


def test_a_chart_needs_one_scale_for_all_its_marks() -> None:
    assert number_style("+bi1").fmt(bare=True)(12.4) == "+12,4"
    for code in ("rs", "mes", "txt"):
        with pytest.raises(StoryError, match="doesn't work in a chart"):
            number_style(code)


def test_styles_carry_their_scale() -> None:
    assert parse_style("mi").factor == 1e-6
    assert parse_style("abs pct1").sign == "abs"
