"""What the marts cover right now: latest month, load date, active insurers."""

from __future__ import annotations

from datetime import date

from src.agent.tools import run_sql
from src.config import get_settings
from src.story.slides import Coverage


def read_coverage() -> Coverage:
    table = f"`{get_settings().gcp_bq_dataset_marts}.fct_seguros`"
    # The dataset name comes from our own settings.
    sql = f"""
        WITH latest AS (SELECT MAX(periodo_ref) AS month FROM {table})
        SELECT
          MAX(periodo_ref) AS latest_month,
          MAX(_ingestion_date) AS loaded_on,
          COUNT(DISTINCT IF(
            periodo_ref > DATE_SUB(latest.month, INTERVAL 12 MONTH) AND premio_emitido > 0,
            entity_code, NULL)) AS insurers
        FROM {table}, latest
    """  # noqa: S608
    (row,) = run_sql(sql)["rows"]
    if row["latest_month"] is None:
        raise RuntimeError(f"{table} is empty: run the ingestion first")
    return Coverage(
        latest_month=date.fromisoformat(row["latest_month"]),
        loaded_on=date.fromisoformat(row["loaded_on"]),
        insurers=row["insurers"],
    )
