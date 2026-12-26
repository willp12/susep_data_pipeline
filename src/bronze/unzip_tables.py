"""Bronze step for every table of the SUSEP zip other than ``Ses_seguros.csv``.

The fact table goes through ``unzip_to_parquet`` and keeps every load. These
don't: each one holds the newest zip only, because SUSEP restates the whole
history in every dump and the raw zips in GCS keep the old ones.

A label on each table says which zip it came from, and a run loads the tables
whose label isn't the newest zip in the bucket. So the same step covers a new
dump, a table added to ``TABLES`` since the last one, and a run that stopped
halfway. A file that comes much smaller than the table isn't loaded: the table
keeps its last good load, and every run tries again.

Format, confirmed on the real zip: ';'-separated, cp1252, stray quotes in the
names of companies, codes padded with spaces. Everything lands as a trimmed
STRING, as in the rest of bronze; dbt staging does the typing.
"""

from __future__ import annotations

import io
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import NamedTuple

import polars as pl
import structlog
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from src.config import get_settings
from src.storage import gcs

log = structlog.get_logger(__name__)


class Table(NamedTuple):
    member: str  # CSV name inside the zip
    name: str  # BigQuery bronze table


TABLES = (
    # The names behind the codes of Ses_seguros.csv.
    Table("Ses_ramos.csv", "ses_ramos"),
    Table("ses_gruposramos.csv", "ses_gruposramos"),
    Table("Ses_cias.csv", "ses_cias"),
    Table("Ses_grupos_economicos.csv", "ses_grupos_economicos"),
    # What it doesn't tell: premium and claims by state, capital, technical
    # provisions, and the money that leaves and changes hands in VGBL.
    Table("SES_UF2.csv", "ses_uf"),
    Table("Ses_pl_margem.csv", "ses_solvencia"),
    Table("ses_provramos.csv", "ses_provisoes"),
    Table("Ses_vgbl_resgates.csv", "ses_vgbl_resgates"),
    Table("Ses_vgbl_fundos.csv", "ses_vgbl_fundos"),
    Table("ses_transferenciasexternas.csv", "ses_transferencias"),
)

_LABEL = "raw_zip"
_CHUNK_CHARS = 1024 * 1024
_MIN_SHARE_OF_ROWS = 0.95  # of the table: each file has the whole history, and only grows


class Refresh(NamedTuple):
    """Names of the tables that were loaded, and of the ones that couldn't be."""

    loaded: list[str]
    failed: list[str]


def to_parquet(archive: zipfile.ZipFile, member: str, folder: Path) -> Path:
    """Turn one CSV of the zip into a Parquet file with trimmed String columns.

    It goes through the disk in pieces: the file by state has 470 MB, and the
    Airflow worker has 1 GB of memory.
    """
    csv, parquet = folder / "table.csv", folder / "table.parquet"
    with (
        io.TextIOWrapper(archive.open(member), "cp1252", errors="replace", newline="") as source,
        csv.open("w", encoding="utf-8", newline="") as target,
    ):
        shutil.copyfileobj(source, target, _CHUNK_CHARS)
    pl.scan_csv(
        csv,
        separator=";",
        infer_schema=False,  # every column as pl.String
        quote_char=None,
        truncate_ragged_lines=True,
    ).with_columns(pl.all().str.strip_chars()).sink_parquet(parquet)
    csv.unlink()
    return parquet


def _label_of(zip_uri: str) -> str:
    """The zip's name as a BigQuery label value: lowercase, digits, "_" and "-", up to 63."""
    return re.sub(r"[^a-z0-9_-]", "-", Path(zip_uri).stem.lower())[-63:]


def _loaded_from(client: bigquery.Client, table_id: str) -> str | None:
    try:
        labels: dict[str, str] = client.get_table(table_id).labels
    except NotFound:
        return None
    return labels.get(_LABEL)


def _refuse_if_cut(client: bigquery.Client, parquet: Path, table_id: str) -> None:
    try:
        rows_now = int(client.get_table(table_id).num_rows or 0)
    except NotFound:
        return
    rows = pl.scan_parquet(parquet).select(pl.len()).collect().item()
    if rows < _MIN_SHARE_OF_ROWS * rows_now:
        raise RuntimeError(
            f"the file has {rows:,} rows and the table {rows_now:,}. "
            "If that is right, run the ingestion again with --accept-changes."
        )


def _load(client: bigquery.Client, parquet: Path, table_id: str, label: str) -> int:
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    with parquet.open("rb") as fh:
        job = client.load_table_from_file(fh, table_id, job_config=job_config)
    job.result()
    table = client.get_table(table_id)
    table.labels = {**table.labels, _LABEL: label}
    client.update_table(table, ["labels"])
    return int(job.output_rows or 0)


def refresh_tables(
    *, accept_changes: bool = False, client: bigquery.Client | None = None
) -> Refresh:
    """Load every table that doesn't come from the newest zip in the bucket.

    ``accept_changes`` also loads the files that came much smaller.
    """
    settings = get_settings()
    newest = gcs.newest_object(settings.gcs_data_bucket, "raw/")
    if newest is None:
        log.warning("tables.no_raw_zip", bucket=settings.gcs_data_bucket)
        return Refresh([], [])

    client = client or bigquery.Client(project=settings.gcp_project_id)
    dataset = f"{settings.gcp_project_id}.{settings.gcp_bq_dataset_bronze}"
    label = _label_of(newest)
    stale = [t for t in TABLES if _loaded_from(client, f"{dataset}.{t.name}") != label]
    log.info("tables.check", newest=newest, stale=[t.name for t in stale])
    result = Refresh([], [])
    if not stale:
        return result

    with tempfile.TemporaryDirectory(prefix="susep-tables-") as tmpdir:
        folder = Path(tmpdir)
        zip_path = folder / "raw.zip"
        gcs.download_file(newest, zip_path)
        with zipfile.ZipFile(zip_path) as archive:
            for table in stale:
                try:
                    parquet = to_parquet(archive, table.member, folder)
                    if not accept_changes:
                        _refuse_if_cut(client, parquet, f"{dataset}.{table.name}")
                    rows = _load(client, parquet, f"{dataset}.{table.name}", label)
                except Exception:
                    # One bad file can't hold back the others, nor the marts.
                    log.exception("tables.load.failed", table=table.name, member=table.member)
                    result.failed.append(table.name)
                else:
                    log.info("tables.load.ok", table=table.name, rows=rows)
                    result.loaded.append(table.name)
    return result


def main() -> int:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(),
        ]
    )
    try:
        result = refresh_tables()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("---")
    print(f"loaded: {', '.join(result.loaded) or 'nothing, every table is current'}")
    if result.failed:
        print(f"ERROR: not loaded: {', '.join(result.failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
