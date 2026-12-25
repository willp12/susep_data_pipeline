from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from src.story.edition import FULL, SHORT, Edition, plan_edition
from tests.story._data import COVERAGE

_MONDAY = date(2026, 12, 28)


def _entry(day: str, edition: str | None = None, period: str | None = None) -> dict[str, Any]:
    return {"stem": day, "date": day, "edition": edition, "period": period}


@pytest.mark.parametrize(
    ("entries", "due"),
    [
        ([], FULL),
        # Reports from before the deck don't say what they covered.
        ([{"stem": "2026-12-21", "date": "2026-12-21"}], FULL),
        ([_entry("2026-12-21", "completa", "2026-09")], FULL),
        ([_entry("2026-12-21", "completa", "2026-10")], SHORT),
        # A short edition doesn't stand for the full deck of its month.
        ([_entry("2026-12-21", "curta", "2026-10")], FULL),
        # The schedule fires after the run that the ingestion started.
        ([_entry("2026-12-28", "completa", "2026-10")], None),
        # Sunday belongs to the week before.
        ([_entry("2026-12-27", "completa", "2026-10")], SHORT),
        # A new month arrived later on a day that already had an edition.
        ([_entry("2026-12-28", "curta", "2026-09")], FULL),
    ],
)
def test_the_manifest_decides_the_edition(
    entries: list[dict[str, Any]], due: Edition | None
) -> None:
    assert plan_edition({"reports": entries}, COVERAGE, _MONDAY) == due


def test_an_ingestion_later_in_the_week_only_brings_an_edition_with_a_new_month() -> None:
    # On Monday SUSEP was down and the short edition went out on the old data.
    monday = [_entry("2026-12-21", "completa", "2026-10"), _entry("2026-12-28", "curta", "2026-10")]
    thursday = date(2026, 12, 31)
    assert plan_edition({"reports": monday}, COVERAGE, thursday) is None
    november = replace(COVERAGE, latest_month=date(2026, 11, 1))
    assert plan_edition({"reports": monday}, november, thursday) == FULL


def test_the_week_does_not_start_over_with_the_year() -> None:
    entries = [
        _entry("2026-12-21", "completa", "2026-10"),
        _entry("2026-12-28", "curta", "2026-10"),
    ]
    assert plan_edition({"reports": entries}, COVERAGE, date(2027, 1, 1)) is None
