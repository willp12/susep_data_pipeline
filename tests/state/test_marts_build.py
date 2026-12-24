"""The marts must be rebuilt when, and only when, the dbt project changed."""

from __future__ import annotations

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


class _FakeClient:
    """Stands in for bigquery.Client; ``labels=None`` means the table is missing."""

    def __init__(self, labels: dict[str, str] | None) -> None:
        self._labels = labels
        self.updated: list[tuple[dict[str, str], list[str]]] = []

    def get_table(self, ref: str) -> Any:
        assert ref == "proj.susep_ses_marts.fct_seguros"
        if self._labels is None:
            raise NotFound("no table")
        return SimpleNamespace(labels=dict(self._labels))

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


def test_stamp_keeps_the_other_labels(dbt_dir: Path) -> None:
    client = _FakeClient({"team": "dados", "dbt_project": "old"})
    mb.stamp_marts(dbt_dir, client=client)  # type: ignore[arg-type]
    expected = {"team": "dados", "dbt_project": mb.project_fingerprint(dbt_dir)}
    assert client.updated == [(expected, ["labels"])]
