"""What the marts cover right now, and whether SUSEP may have something newer."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta

from src.agent.tools import run_sql
from src.config import get_settings
from src.story.slides import Coverage


def read_coverage(today: date) -> Coverage:
    settings = get_settings()
    marts = settings.gcp_bq_dataset_marts
    table = f"`{marts}.fct_seguros`"
    # The dataset names come from our own settings.
    sql = f"""
        WITH latest AS (SELECT MAX(periodo_ref) AS month FROM {table})
        SELECT
          MAX(periodo_ref) AS latest_month,
          MAX(_ingestion_date) AS loaded_on,
          COUNT(DISTINCT IF(
            periodo_ref > DATE_SUB(latest.month, INTERVAL 12 MONTH) AND premio_emitido > 0,
            entity_code, NULL)) AS insurers,
          (SELECT table_name FROM `{marts}.INFORMATION_SCHEMA.TABLES`
           WHERE table_name IN ('fct_seguros', 'fct_pulso')
           ORDER BY creation_time DESC LIMIT 1) AS last_built
        FROM {table}, latest
    """  # noqa: S608
    (row,) = run_sql(sql)["rows"]
    if row["latest_month"] is None:
        raise RuntimeError(f"{table} is empty: run the ingestion first")
    # dbt builds the pulse from the indicators, and those from the fact table.
    if row["last_built"] != "fct_pulso":
        raise RuntimeError(
            "the last dbt build stopped between fct_seguros and fct_pulso, so the marts hold "
            "parts of two loads: run the ingestion again"
        )
    checks = run_sql(f"""
        SELECT DISTINCT ingestion_date AS day, status
        FROM `{settings.gcp_bq_dataset_bronze}.ingestion_log`
        WHERE status IN ('ingested', 'no_change')
    """)["rows"]  # noqa: S608
    loaded_on = date.fromisoformat(row["loaded_on"])
    current_on = _last_day_up_to_date(checks, loaded_on)
    # SUSEP regenerates its file on Mondays, in the small hours.
    monday = today - timedelta(days=today.weekday())
    return Coverage(
        latest_month=date.fromisoformat(row["latest_month"]),
        loaded_on=loaded_on,
        insurers=row["insurers"],
        unchecked_since=current_on if current_on and current_on < monday else None,
    )


def _last_day_up_to_date(checks: Iterable[Mapping[str, str]], loaded_on: date) -> date | None:
    """When SUSEP was last seen with nothing that the marts don't have."""
    found = [(date.fromisoformat(check["day"]), check["status"]) for check in checks]
    # A dump that was downloaded and got no further, because the load or dbt failed.
    missing = min(
        (day for day, status in found if status == "ingested" and day > loaded_on),
        default=date.max,
    )
    return max((day for day, _ in found if day < missing), default=None)
