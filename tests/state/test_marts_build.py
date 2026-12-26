"""The marts must be rebuilt when the dbt project or the data changed, and only then."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from google.api_core.exceptions import NotFound

import src.state.marts_build as mb
from src.config import Settings


@pytest.fixture
def dbt_dir(tmp_path: Path) -> Path:
    (tmp_path / "models").mkdir()
    (tmp_path / "seeds").mkdir()
    (tmp_path / "dbt_project.yml").write_bytes(b"name: x\n")
    (tmp_path / "models" / "fct.sql").write_bytes(b"select 1\nfrom t\n")
    (tmp_path / "seeds" / "grupos.csv").write_bytes(b"a,b\n1,2\n")
    return tmp_path


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mb, "get_settings", lambda: Settings(gcp_project_id="proj"))


def _at(hour: int) -> datetime:
    return datetime(2026, 12, 14, hour, tzinfo=UTC)


class _FakeClient:
    """Stands in for bigquery.Client; ``labels=None`` means the fact table is missing.

    The marts were built at noon, the bronze tables were loaded at ``loaded`` and
    the log is written to by every run, so it is always newer.
    """

    def __init__(self, labels: dict[str, str] | None, loaded: tuple[int, ...] = (10, 11)) -> None:
        self._labels = labels
        self._bronze = [
            SimpleNamespace(table_id=f"ses_{hour}", modified=_at(hour)) for hour in loaded
        ]
        self._bronze.append(SimpleNamespace(table_id="ingestion_log", modified=_at(23)))
        self.updated: list[tuple[dict[str, str], list[str]]] = []

    def list_tables(self, dataset: str) -> list[Any]:
        assert dataset == "proj.susep_ses_bronze"
        return self._bronze

    def get_table(self, ref: Any) -> Any:
        if ref in self._bronze:
            return ref
        assert ref == "proj.susep_ses_marts.fct_seguros"
        if self._labels is None:
            raise NotFound("no table")
        return SimpleNamespace(labels=dict(self._labels), created=_at(12))

    def update_table(self, table: Any, fields: list[str]) -> None:
        self.updated.append((table.labels, fields))


def test_fingerprint_is_a_valid_bigquery_label(dbt_dir: Path) -> None:
    value = mb.project_fingerprint(dbt_dir)
    assert len(value) <= 63
    assert value.isalnum() and value == value.lower()


def test_fingerprint_ignores_line_endings(dbt_dir: Path) -> None:
    before = mb.project_fingerprint(dbt_dir)
    model = dbt_dir / "models" / "fct.sql"
    model.write_bytes(model.read_bytes().replace(b"\n", b"\r\n"))
    assert mb.project_fingerprint(dbt_dir) == before


@pytest.mark.parametrize("name", ["models/fct.sql", "seeds/grupos.csv", "dbt_project.yml"])
def test_fingerprint_changes_with_the_project(dbt_dir: Path, name: str) -> None:
    before = mb.project_fingerprint(dbt_dir)
    (dbt_dir / name).write_bytes(b"changed\n")
    assert mb.project_fingerprint(dbt_dir) != before


def test_fingerprint_sees_a_renamed_file(dbt_dir: Path) -> None:
    before = mb.project_fingerprint(dbt_dir)
    (dbt_dir / "models" / "fct.sql").rename(dbt_dir / "models" / "fato.sql")
    assert mb.project_fingerprint(dbt_dir) != before


def test_fingerprint_ignores_tests_and_build_output(dbt_dir: Path) -> None:
    before = mb.project_fingerprint(dbt_dir)
    for folder in ("tests", "target", "logs"):
        (dbt_dir / folder).mkdir()
        (dbt_dir / folder / "x.sql").write_bytes(b"select 1\n")
    assert mb.project_fingerprint(dbt_dir) == before


def test_marts_are_current_only_when_the_label_matches(dbt_dir: Path) -> None:
    current = {"dbt_project": mb.project_fingerprint(dbt_dir)}
    assert mb.marts_are_current(dbt_dir, client=_FakeClient(current))  # type: ignore[arg-type]
    for labels in ({"dbt_project": "other"}, {}, None):
        assert not mb.marts_are_current(dbt_dir, client=_FakeClient(labels))  # type: ignore[arg-type]


def test_marts_older_than_a_table_are_not_current(dbt_dir: Path) -> None:
    # A run that loaded data and failed in dbt leaves them like this.
    current = {"dbt_project": mb.project_fingerprint(dbt_dir)}
    client = _FakeClient(current, loaded=(10, 13))
    assert not mb.marts_are_current(dbt_dir, client=client)  # type: ignore[arg-type]


class _FakeQuery:
    def __init__(self, *rows: Any) -> None:
        self._rows = rows

    def query(self, sql: str) -> Any:
        assert "`proj.susep_ses_marts.fct_seguros`" in sql
        return SimpleNamespace(result=lambda: iter(self._rows))


def test_read_marts_gives_the_last_month_and_when_it_was_loaded() -> None:
    row = SimpleNamespace(month=date(2026, 10, 1), loaded_on=date(2026, 12, 15))
    assert mb.read_marts(client=_FakeQuery(row)) == (  # type: ignore[arg-type]
        date(2026, 10, 1),
        date(2026, 12, 15),
    )


def test_read_marts_before_the_first_build(monkeypatch: pytest.MonkeyPatch) -> None:
    empty = _FakeQuery(SimpleNamespace(month=None, loaded_on=None))
    assert mb.read_marts(client=empty) is None  # type: ignore[arg-type]

    def missing() -> Any:
        raise NotFound("no table")

    client = SimpleNamespace(query=lambda sql: SimpleNamespace(result=missing))
    assert mb.read_marts(client=client) is None  # type: ignore[arg-type]


def test_stamp_keeps_the_other_labels(dbt_dir: Path) -> None:
    client = _FakeClient({"team": "dados", "dbt_project": "old"})
    mb.stamp_marts(dbt_dir, client=client)  # type: ignore[arg-type]
    expected = {"team": "dados", "dbt_project": mb.project_fingerprint(dbt_dir)}
    assert client.updated == [(expected, ["labels"])]
