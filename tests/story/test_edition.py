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
        # A new month arrived later on a day that already had an edition.
        ([_entry("2026-12-28", "curta", "2026-09")], FULL),
    ],
)
def test_the_manifest_decides_the_edition(
    entries: list[dict[str, Any]], due: Edition | None
) -> None:
    assert plan_edition({"reports": entries}, COVERAGE, _MONDAY) == due
