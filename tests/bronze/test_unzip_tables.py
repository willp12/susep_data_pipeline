"""The tables other than the fact one: how a CSV is read, and when it is loaded again."""

from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest
from google.api_core.exceptions import NotFound

import src.bronze.unzip_tables as ut
from src.config import Settings

NEWEST = "gs://bucket/raw/2026-12-15/BaseCompleta_20261215T093242Z.zip"
LABEL = "basecompleta_20261215t093242z"


def _zip(folder: Path, members: dict[str, bytes]) -> Path:
    path = folder / "base.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def _read(tmp_path: Path, content: bytes) -> pl.DataFrame:
    with zipfile.ZipFile(_zip(tmp_path, {"t.csv": content})) as archive:
        return pl.read_parquet(ut.to_parquet(archive, "t.csv", tmp_path))


def test_codes_are_trimmed_and_text_is_cp1252(tmp_path: Path) -> None:
    # The dash of SUSEP's names is 0x96: a control character in latin-1.
    raw = b"coramo;noramo\n0656      ;0656 - R.C. Aquavi\xe1rio Carga\x96RCA-C  \n0111;Vida\n"
    assert _read(tmp_path, raw).to_dicts() == [
        {"coramo": "0656", "noramo": "0656 - R.C. Aquaviário Carga–RCA-C"},
        {"coramo": "0111", "noramo": "Vida"},
    ]


def test_stray_quotes_are_part_of_the_name(tmp_path: Path) -> None:
    df = _read(tmp_path, b'Coenti;Noenti\n04740     ;ACME "BIG" SEGUROS S.A.\n')
    assert df["Noenti"].to_list() == ['ACME "BIG" SEGUROS S.A.']


def test_amounts_stay_as_text_and_empty_cells_are_null(tmp_path: Path) -> None:
    df = _read(tmp_path, b"coenti;valor\r\n05177;108252392,92\r\n05886;\r\n")
    assert df.schema == {"coenti": pl.String, "valor": pl.String}
    assert df["valor"].to_list() == ["108252392,92", None]


class _FakeClient:
    """Stands in for bigquery.Client: tables by name, with their label and rows."""

    def __init__(self, labels: dict[str, str | None], num_rows: int = 1) -> None:
        self.labels = labels
        self.num_rows = num_rows  # of every table, before any load
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def get_table(self, table_id: str) -> Any:
        name = table_id.removeprefix("proj.susep_ses_bronze.")
        if name not in self.labels:
            raise NotFound(name)
        label = self.labels[name]
        labels = {"raw_zip": label} if label else {}
        return SimpleNamespace(name=name, labels=labels, num_rows=self.num_rows)

    def load_table_from_file(self, fh: Any, table_id: str, *, job_config: Any) -> Any:
        assert job_config.write_disposition == "WRITE_TRUNCATE"
        name = table_id.removeprefix("proj.susep_ses_bronze.")
        self.rows[name] = pl.read_parquet(fh.read()).to_dicts()
        self.labels.setdefault(name, None)
        return SimpleNamespace(result=lambda: None, output_rows=len(self.rows[name]))

    def update_table(self, table: Any, fields: list[str]) -> None:
        assert fields == ["labels"]
        self.labels[table.name] = table.labels["raw_zip"]


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """A bucket whose newest zip has two tables, and the URIs downloaded from it."""
    source = _zip(tmp_path, {"A.csv": b"x\n1\n2\n", "B.csv": b"y\n3\n"})
    downloads: list[str] = []

    def download(uri: str, dest: Path) -> None:
        downloads.append(uri)
        dest.write_bytes(source.read_bytes())

    monkeypatch.setattr(ut, "TABLES", (ut.Table("A.csv", "a"), ut.Table("B.csv", "b")))
    monkeypatch.setattr(ut, "get_settings", lambda: Settings(gcp_project_id="proj"))
    monkeypatch.setattr(ut.gcs, "newest_object", lambda bucket, prefix: NEWEST)
    monkeypatch.setattr(ut.gcs, "download_file", download)
    return downloads


def test_loads_what_is_missing_or_comes_from_an_older_zip(bucket: list[str]) -> None:
    client = _FakeClient({"a": "basecompleta_20261208t020131z"})  # and no table "b"
    assert ut.refresh_tables(client=client) == (["a", "b"], [])
    assert client.rows == {"a": [{"x": "1"}, {"x": "2"}], "b": [{"y": "3"}]}
    assert client.labels == {"a": LABEL, "b": LABEL}
    assert bucket == [NEWEST]  # one download for all of them


def test_a_table_loaded_by_hand_has_no_label_and_is_loaded_again(bucket: list[str]) -> None:
    client = _FakeClient({"a": None, "b": LABEL})
    assert ut.refresh_tables(client=client) == (["a"], [])


def test_nothing_is_downloaded_when_every_table_is_current(bucket: list[str]) -> None:
    client = _FakeClient({"a": LABEL, "b": LABEL})
    assert ut.refresh_tables(client=client) == ([], [])
    assert bucket == []


def test_a_file_missing_from_the_zip_does_not_stop_the_others(
    bucket: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ut, "TABLES", (ut.Table("Renamed.csv", "a"), ut.Table("B.csv", "b")))
    client = _FakeClient({"a": "older"})
    assert ut.refresh_tables(client=client) == (["b"], ["a"])
    # It keeps the rows and the label it had, so the next run tries again.
    assert client.labels == {"a": "older", "b": LABEL}


def test_a_file_that_comes_cut_does_not_replace_the_table(bucket: list[str]) -> None:
    client = _FakeClient({"a": "older", "b": LABEL}, num_rows=3)  # and the file has 2
    assert ut.refresh_tables(client=client) == ([], ["a"])
    assert client.rows == {}
    assert client.labels["a"] == "older"


def test_a_smaller_file_goes_in_when_someone_accepts_it(bucket: list[str]) -> None:
    client = _FakeClient({"a": "older", "b": LABEL}, num_rows=3)
    assert ut.refresh_tables(accept_changes=True, client=client) == (["a"], [])


@pytest.mark.parametrize(("rows", "refused"), [(94, True), (95, False), (120, False)])
def test_a_few_rows_less_are_no_cut(tmp_path: Path, rows: int, refused: bool) -> None:
    parquet = tmp_path / "t.parquet"
    pl.DataFrame({"x": ["1"] * rows}).write_parquet(parquet)
    client: Any = _FakeClient({"a": "older"}, num_rows=100)
    if refused:
        with pytest.raises(RuntimeError, match="94 rows and the table 100"):
            ut._refuse_if_cut(client, parquet, "proj.susep_ses_bronze.a")
    else:
        ut._refuse_if_cut(client, parquet, "proj.susep_ses_bronze.a")


def test_nothing_to_do_before_the_first_ingest(
    bucket: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ut.gcs, "newest_object", lambda bucket, prefix: None)
    assert ut.refresh_tables(client=_FakeClient({})) == ([], [])


def test_labels_are_valid_in_bigquery() -> None:
    assert ut._label_of(NEWEST) == LABEL
    assert ut._label_of("gs://b/raw/Base Completa (1).zip") == "base-completa--1-"
    assert len(ut._label_of(f"gs://b/raw/{'x' * 90}.zip")) == 63


def test_no_two_files_go_to_the_same_table() -> None:
    assert len({table.name for table in ut.TABLES}) == len(ut.TABLES)
