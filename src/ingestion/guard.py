"""Hold back a dump that doesn't look like the last one.

SUSEP restates the whole history in every dump, and the marts are rebuilt from
the newest one. A file that comes cut, with an empty column or with repeated
rows would rewrite thirty years of figures, and the report would explain the
difference as if the market had changed. So, before a new file goes anywhere,
it's compared with the last load, month by month:

- every row has a month, every value is a number and no row is repeated;
- every month of the last load is back, with about the same rows and amounts;
- a new month looks like the one before it.

The limits are far from anything seen so far. Over the 25 loads from April to
December 2026, no month changed by more than 1.1% in rows or 3.6% in an amount.
Since 2014, no month had less than 97% of the rows of the one before, nor less
than 25% of an amount.

SUSEP may really restate its history one day. Whoever checks that it did runs
the ingestion with ``--accept-changes``, which waives the last two rules. The
first has no way around: a file that breaks it would be read wrong.
"""

from __future__ import annotations

import tempfile
import zipfile
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path
from typing import Any

import polars as pl
import structlog
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from src.bronze.unzip_to_parquet import TARGET_CSV_NAME
from src.config import get_settings

log = structlog.get_logger(__name__)

KEY = ("damesano", "coenti", "cogrupo", "coramo")
# What premium, loss ratio and commission are made of.
AMOUNTS = (
    "premio_de_seguros",
    "premio_emitido_cap",
    "premio_ganho",
    "sinistro_ocorrido",
    "desp_com",
    "despesa_resseguros",
    "receita_resseguro",
)

_MAX_CHANGE_IN_ROWS = 0.05
_MAX_CHANGE_IN_AMOUNT = 0.10  # of the sum of the absolute values: some are negative
_MIN_ROWS_OF_NEW_MONTH = 0.90  # of the month before
_MIN_AMOUNT_OF_NEW_MONTH = 0.10

# By month (YYYYMM): "rows" and, for each amount, its sum and "<amount>_abs".
Months = Mapping[str, Mapping[str, Any]]


class SuspiciousDumpError(RuntimeError):
    """The new dump was refused, and nothing of it was stored."""

    _SHOWN = 10

    def __init__(self, problems: list[str], advice: str) -> None:
        shown = [f"- {problem}" for problem in problems[: self._SHOWN]]
        if len(problems) > self._SHOWN:
            shown.append(f"- and {len(problems) - self._SHOWN} more")
        super().__init__(
            "\n".join(["SUSEP's new file was refused, and nothing was loaded:", *shown, advice])
        )


def check_dump(
    zip_path: Path, *, accept_changes: bool = False, client: bigquery.Client | None = None
) -> None:
    """Raise ``SuspiciousDumpError`` unless the new dump can go in."""
    with tempfile.TemporaryDirectory(prefix="susep-guard-") as folder:
        with zipfile.ZipFile(zip_path) as archive:
            csv = Path(archive.extract(TARGET_CSV_NAME, folder))
        new, problems = read_months(csv)
    if problems:
        raise SuspiciousDumpError(
            problems, "It would be read wrong: the code has to change before it goes in."
        )
    changes = compare(new, last_load(client))
    log.info("guard.checked", months=len(new), changes=changes[: SuspiciousDumpError._SHOWN])
    if changes and not accept_changes:
        raise SuspiciousDumpError(
            changes, "If SUSEP did restate its data, run the ingestion with --accept-changes."
        )


def read_months(csv: Path) -> tuple[Months, list[str]]:
    """The new file by month, and what is wrong with it whatever came before."""
    # Every column that matters is a code or a number, so the encoding doesn't.
    lines = pl.scan_csv(
        csv, separator=";", infer_schema=False, encoding="utf8-lossy", quote_char=None
    )
    columns = lines.collect_schema().names()
    if missing := [name for name in (*KEY, *AMOUNTS) if name not in columns]:
        return {}, [f"the file has no column {name}" for name in missing]

    amounts = {name: _number(name) for name in columns if name not in KEY}
    unread = lines.select(
        (amount.is_null() & pl.col(name).is_not_null()).sum().alias(name)
        for name, amount in amounts.items()
    ).collect(engine="streaming")
    problems = [
        f"{count:,} values of {name} aren't numbers"
        for name, count in unread.row(0, named=True).items()
        if count
    ]
    keys = lines.group_by(KEY).len().select(pl.col("len").sum() - pl.len())
    if repeated := keys.collect(engine="streaming").item():
        problems.append(f"{repeated:,} rows repeat the month, insurer, group and ramo of another")
    month = pl.col("damesano").str.strip_chars()
    loose = lines.filter(~month.str.contains(r"^\d{6}$").fill_null(False)).select(pl.len())
    if undated := loose.collect(engine="streaming").item():
        problems.append(f"{undated:,} rows have no month")

    months = (
        lines.group_by(month=month)
        .agg(
            pl.len().alias("rows"),
            *(amounts[name].sum().alias(name) for name in AMOUNTS),
            *(amounts[name].abs().sum().alias(f"{name}_abs") for name in AMOUNTS),
        )
        .collect(engine="streaming")
    )
    return {row["month"]: row for row in months.iter_rows(named=True)}, problems


def _number(name: str) -> pl.Expr:
    """The same reading as the dbt macro ``br_to_numeric``, where NaN is no number."""
    text = pl.col(name).str.strip_chars().str.replace(",", ".", literal=True)
    number = text.cast(pl.Float64, strict=False)
    return pl.when(number.is_finite()).then(number)


def last_load(client: bigquery.Client | None = None) -> Months:
    """The newest load in bronze, by month. Empty before the first one."""
    settings = get_settings()
    client = client or bigquery.Client(project=settings.gcp_project_id)
    table = f"{settings.gcp_project_id}.{settings.gcp_bq_dataset_bronze}.ses_seguros"
    try:
        # Asked apart, because a subquery wouldn't spare the other partitions.
        loads = [day for day in client.list_partitions(table) if day.isdigit()]
    except NotFound:
        loads = []
    if not loads:
        return {}
    number = "SAFE_CAST(REPLACE({}, ',', '.') AS FLOAT64)"
    amounts = ", ".join(
        f"IFNULL(SUM({number.format(name)}), 0) AS {name}, "
        f"IFNULL(SUM(ABS({number.format(name)})), 0) AS {name}_abs"
        for name in AMOUNTS
    )
    # The table name comes from our own settings and the day from BigQuery.
    query = f"""
        SELECT TRIM(damesano) AS month, COUNT(*) AS `rows`, {amounts}
        FROM `{table}`
        WHERE _ingestion_date = PARSE_DATE('%Y%m%d', '{max(loads)}')
        GROUP BY month
    """  # noqa: S608
    return {row["month"]: dict(row.items()) for row in client.query(query).result()}


def compare(new: Months, last: Months) -> list[str]:
    """Where a new dump strays from the last load, newest month first."""
    if not last:
        return []
    problems = []
    for month, before in sorted(last.items(), reverse=True):
        now = new.get(month)
        if now is None:
            problems.append(f"{month} is gone")
            continue
        if abs(now["rows"] - before["rows"]) > _MAX_CHANGE_IN_ROWS * before["rows"]:
            problems.append(f"{month} went from {before['rows']:,} to {now['rows']:,} rows")
        problems += [
            f"{name} of {month} went from {_millions(before[name])} to {_millions(now[name])}"
            for name in AMOUNTS
            if abs(now[name] - before[name]) > _MAX_CHANGE_IN_AMOUNT * before[f"{name}_abs"]
        ]
    for (_, before), (month, now) in pairwise(sorted(new.items())):
        if month in last:
            continue
        if now["rows"] < _MIN_ROWS_OF_NEW_MONTH * before["rows"]:
            problems.append(
                f"{month} is new and has {now['rows']:,} rows; the month before, {before['rows']:,}"
            )
        problems += [
            f"{month} is new and has almost no {name}"
            for name in AMOUNTS
            if now[f"{name}_abs"] < _MIN_AMOUNT_OF_NEW_MONTH * before[f"{name}_abs"]
        ]
    return problems


def _millions(amount: float) -> str:
    return f"R$ {amount / 1e6:,.1f} million"
