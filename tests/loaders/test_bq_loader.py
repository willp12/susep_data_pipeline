"""Which dumps the fact table already has."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from google.api_core.exceptions import NotFound

import src.loaders.bq_loader as bl
from src.config import Settings


@pytest.mark.parametrize(
    ("partitions", "loaded"),
    [(["20261208", "20261215"], True), (["20261208", "__NULL__"], False), (None, False)],
    ids=["loaded", "another day", "no table yet"],
)
def test_a_dump_is_loaded_when_its_day_has_a_partition(
    monkeypatch: pytest.MonkeyPatch, partitions: list[str] | None, loaded: bool
) -> None:
    def list_partitions(table: str) -> list[str]:
        assert table == "proj.susep_ses_bronze.ses_seguros"
        if partitions is None:
            raise NotFound("no table")
        return partitions

    client = SimpleNamespace(list_partitions=list_partitions)
    monkeypatch.setattr(bl, "get_settings", lambda: Settings(gcp_project_id="proj"))
    monkeypatch.setattr(bl.bigquery, "Client", lambda **_: client)
    assert bl.is_loaded(date(2026, 12, 15)) is loaded
