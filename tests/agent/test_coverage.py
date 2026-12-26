from datetime import date
from typing import Any

import pytest

import src.agent.coverage as coverage
from src.config import Settings


def _marts(
    monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], *checks: tuple[str, str]
) -> list[str]:
    """What BigQuery answers: a row about the marts, and the days that SUSEP was checked."""
    asked: list[str] = []
    log = [{"day": day, "status": status} for day, status in checks]

    def fake_run_sql(sql: str) -> dict[str, Any]:
        asked.append(sql)
        return {"rows": log if "`bronze.ingestion_log`" in sql else [row]}

    monkeypatch.setattr(coverage, "run_sql", fake_run_sql)
    monkeypatch.setattr(
        coverage,
        "get_settings",
        lambda: Settings(gcp_bq_dataset_marts="marts", gcp_bq_dataset_bronze="bronze"),
    )
    return asked


_ROW = {
    "latest_month": "2026-10-01",
    "loaded_on": "2026-12-15",
    "insurers": 146,
    "last_built": "fct_pulso",
}


def test_coverage_comes_from_the_fact_table(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _marts(monkeypatch, _ROW)
    found = coverage.read_coverage(date(2026, 12, 15))
    assert (found.latest_month, found.loaded_on, found.insurers) == (
        date(2026, 10, 1),
        date(2026, 12, 15),
        146,
    )
    assert "`marts.fct_seguros`" in asked[0]


_LOADED = ("2026-12-15", "ingested")


@pytest.mark.parametrize(
    ("today", "checks", "current_on"),
    [
        (date(2026, 12, 21), [_LOADED, ("2026-12-21", "no_change")], None),
        # SUSEP was down on Monday, and the last answer is from the week before.
        (date(2026, 12, 21), [_LOADED, ("2026-12-17", "no_change")], date(2026, 12, 17)),
        (date(2026, 12, 21), [_LOADED], date(2026, 12, 15)),
        # Whatever the day, one check since Monday is enough.
        (date(2026, 12, 25), [_LOADED, ("2026-12-21", "no_change")], None),
        (date(2026, 12, 27), [_LOADED, ("2026-12-20", "no_change")], date(2026, 12, 20)),
        # Monday's dump was stored, and the load or dbt failed: the next checks
        # find nothing new at SUSEP, and still the marts don't have it.
        (
            date(2026, 12, 24),
            [
                _LOADED,
                ("2026-12-17", "no_change"),
                ("2026-12-21", "ingested"),
                ("2026-12-22", "ingested"),
                ("2026-12-24", "no_change"),
            ],
            date(2026, 12, 17),
        ),
        (date(2026, 12, 21), [], None),  # an empty log says nothing
    ],
)
def test_the_reader_is_told_when_susep_may_have_newer_data(
    monkeypatch: pytest.MonkeyPatch,
    today: date,
    checks: list[tuple[str, str]],
    current_on: date | None,
) -> None:
    _marts(monkeypatch, _ROW, *checks)
    found = coverage.read_coverage(today)
    assert found.unchecked_since == current_on
    assert ("pode haver mais novos" in found.caveat) is (current_on is not None)


@pytest.mark.parametrize("last_built", ["fct_seguros", None])
def test_marts_that_mix_two_loads_stop_the_run(
    monkeypatch: pytest.MonkeyPatch, last_built: str | None
) -> None:
    _marts(monkeypatch, {**_ROW, "last_built": last_built})
    with pytest.raises(RuntimeError, match="parts of two loads"):
        coverage.read_coverage(date(2026, 12, 21))


def test_empty_marts_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _marts(monkeypatch, {**dict.fromkeys(_ROW), "insurers": 0})
    with pytest.raises(RuntimeError, match="run the ingestion first"):
        coverage.read_coverage(date(2026, 12, 21))
