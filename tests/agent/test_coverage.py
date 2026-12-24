from datetime import date
from typing import Any

import pytest

import src.agent.coverage as coverage
from src.config import Settings


def _marts(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any]) -> list[str]:
    asked: list[str] = []

    def fake_run_sql(sql: str) -> dict[str, Any]:
        asked.append(sql)
        return {"rows": [row]}

    monkeypatch.setattr(coverage, "run_sql", fake_run_sql)
    monkeypatch.setattr(coverage, "get_settings", lambda: Settings(gcp_bq_dataset_marts="marts"))
    return asked


def test_coverage_comes_from_the_fact_table(monkeypatch: pytest.MonkeyPatch) -> None:
    row = {"latest_month": "2026-10-01", "loaded_on": "2026-12-15", "insurers": 146}
    asked = _marts(monkeypatch, row)
    found = coverage.read_coverage()
    assert (found.latest_month, found.loaded_on, found.insurers) == (
        date(2026, 10, 1),
        date(2026, 12, 15),
        146,
    )
    assert "`marts.fct_seguros`" in asked[0]


def test_empty_marts_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _marts(monkeypatch, {"latest_month": None, "loaded_on": None, "insurers": 0})
    with pytest.raises(RuntimeError, match="run the ingestion first"):
        coverage.read_coverage()
