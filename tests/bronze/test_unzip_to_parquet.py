"""The fact table's Parquet carries the day its zip was downloaded."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path

import polars as pl
import pytest

import src.bronze.unzip_to_parquet as up
from src.config import Settings

_KEY = "raw/2026-12-15/BaseCompleta_20261215T093259Z.zip"


def test_a_late_load_keeps_the_day_of_the_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A zip that an earlier run stored and didn't load goes in days later, and
    # the reports say "carga de" that day.
    uploaded: dict[str, pl.DataFrame] = {}

    def download(uri: str, dest: Path) -> None:
        assert uri == f"gs://bucket/{_KEY}"
        with zipfile.ZipFile(dest, "w") as archive:
            archive.writestr(up.TARGET_CSV_NAME, "damesano;coenti\n202610;05495\n")

    def upload(local: Path, bucket: str, key: str) -> str:
        uploaded[key] = pl.read_parquet(local)
        return f"gs://{bucket}/{key}"

    monkeypatch.setattr(up, "get_settings", lambda: Settings(gcs_data_bucket="bucket"))
    monkeypatch.setattr(up.gcs, "download_file", download)
    monkeypatch.setattr(up.gcs, "upload_file", upload)

    summary = up.run_bronze_build(f"gs://bucket/{_KEY}")
    ((key, rows),) = uploaded.items()
    assert summary["bronze_gcs_uri"] == f"gs://bucket/{key}"
    assert key.startswith("bronze/ses_seguros/ingestion_date=2026-12-15/")
    assert rows.to_dicts() == [
        {
            "damesano": "202610",
            "coenti": "05495",
            "_ingestion_date": date(2026, 12, 15),
            "_source_file_name": "Ses_seguros.csv",
        }
    ]


def test_a_zip_kept_somewhere_else_has_no_day() -> None:
    with pytest.raises(ValueError, match="no download day"):
        up.download_day("gs://bucket/avulsos/BaseCompleta.zip")
