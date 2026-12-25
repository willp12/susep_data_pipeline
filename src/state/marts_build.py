"""Tells whether the marts are up to date, and what they hold.

They are when both of these hold for ``fct_seguros``:

  * it was built from the current dbt project. Every good build stamps a
    fingerprint of the project on the table, as a label. So a merged change (a
    new column, a merger added to a seed) doesn't wait for the next SUSEP dump;
  * it is newer than every bronze table. So a run that loaded data and failed
    in dbt is made up for by the next one.

A ``dbt build`` run by hand recreates the table without the label, so the next
ingest rebuilds once more. That is harmless: the build is idempotent.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple

import structlog
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from src.config import get_settings

log = structlog.get_logger(__name__)

_LABEL = "dbt_project"
_TABLE_NAME = "fct_seguros"
# What shapes the tables. Data tests are left out: they don't change the marts.
_PROJECT_PARTS = ("dbt_project.yml", "macros", "models", "seeds")
_NOT_DATA = "ingestion_log"  # the one bronze table that every run writes to


class MartsData(NamedTuple):
    """The last month the marts have, and the day its dump was downloaded."""

    month: date
    loaded_on: date


def _project_files(dbt_dir: Path) -> Iterator[Path]:
    for part in _PROJECT_PARTS:
        path = dbt_dir / part
        if path.is_file():
            yield path
        else:
            yield from (file for file in path.rglob("*") if file.is_file())


def project_fingerprint(dbt_dir: Path) -> str:
    """Hash the dbt project's files, the same on Windows and Linux checkouts."""
    files = {file.relative_to(dbt_dir).as_posix(): file for file in _project_files(dbt_dir)}
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0")
        digest.update(files[name].read_bytes().replace(b"\r\n", b"\n") + b"\0")
    # BigQuery label values: lowercase letters, digits, "_" and "-", up to 63.
    return digest.hexdigest()[:40]


def _client() -> bigquery.Client:
    return bigquery.Client(project=get_settings().gcp_project_id)


def _fq_table() -> str:
    s = get_settings()
    return f"{s.gcp_project_id}.{s.gcp_bq_dataset_marts}.{_TABLE_NAME}"


def _last_load(client: bigquery.Client) -> datetime:
    s = get_settings()
    tables = client.list_tables(f"{s.gcp_project_id}.{s.gcp_bq_dataset_bronze}")
    last: datetime = max(client.get_table(t).modified for t in tables if t.table_id != _NOT_DATA)
    return last


def marts_are_current(dbt_dir: Path, *, client: bigquery.Client | None = None) -> bool:
    """True when the marts were built from ``dbt_dir``, after the last load."""
    client = client or _client()
    try:
        fact = client.get_table(_fq_table())
    except NotFound:
        log.warning("marts.missing", table=_fq_table())
        return False
    built_from, current = fact.labels.get(_LABEL), project_fingerprint(dbt_dir)
    last_load = _last_load(client)
    log.info(
        "marts.check",
        built_from=built_from,
        current=current,
        built_at=str(fact.created),
        last_load=str(last_load),
    )
    return built_from == current and bool(fact.created > last_load)


def read_marts(*, client: bigquery.Client | None = None) -> MartsData | None:
    """What the marts hold now; None before their first build."""
    client = client or _client()
    query = f"""
        SELECT MAX(periodo_ref) AS month, MAX(_ingestion_date) AS loaded_on
        FROM `{_fq_table()}`
    """  # noqa: S608 -- table ref from validated settings, not user input
    try:
        (row,) = client.query(query).result()
    except NotFound:
        return None
    return MartsData(row.month, row.loaded_on) if row.month else None


def stamp_marts(dbt_dir: Path, *, client: bigquery.Client | None = None) -> None:
    """Record on the fact table that it was built from ``dbt_dir``."""
    client = client or _client()
    table = client.get_table(_fq_table())
    table.labels = {**table.labels, _LABEL: project_fingerprint(dbt_dir)}
    client.update_table(table, ["labels"])
