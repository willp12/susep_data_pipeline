"""Tracks which version of the dbt project the marts were built from.

The marts used to be rebuilt only when a new SUSEP dump landed, so a merged dbt
change (a new column, a merger added to a seed) could wait up to a month to
reach BigQuery. Now every build stamps a fingerprint of the dbt project on
``fct_seguros`` as a table label, and the weekly ingest rebuilds the marts when
the label no longer matches the code.

A ``dbt build`` run by hand recreates the table without the label, so the next
ingest rebuilds once more. That is harmless: the build is idempotent.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

import structlog
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from src.config import get_settings

log = structlog.get_logger(__name__)

_LABEL = "dbt_project"
_TABLE_NAME = "fct_seguros"
# What shapes the tables. Data tests are left out: they don't change the marts.
_PROJECT_PARTS = ("dbt_project.yml", "macros", "models", "seeds")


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


def marts_are_current(dbt_dir: Path, *, client: bigquery.Client | None = None) -> bool:
    """True when the marts were built from the dbt project in ``dbt_dir``."""
    client = client or _client()
    built_from: str | None = None
    try:
        built_from = client.get_table(_fq_table()).labels.get(_LABEL)
    except NotFound:
        log.warning("marts.missing", table=_fq_table())
    current = project_fingerprint(dbt_dir)
    log.info("marts.fingerprint", built_from=built_from, current=current)
    return built_from == current


def stamp_marts(dbt_dir: Path, *, client: bigquery.Client | None = None) -> None:
    """Record on the fact table that it was built from ``dbt_dir``."""
    client = client or _client()
    table = client.get_table(_fq_table())
    table.labels = {**table.labels, _LABEL: project_fingerprint(dbt_dir)}
    client.update_table(table, ["labels"])
