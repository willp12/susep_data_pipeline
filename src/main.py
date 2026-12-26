"""End-to-end orchestration: scrape → raw → bronze → BQ load → dbt build.

The entrypoint of the scheduled ingestion, and of a run by hand. A flat function
rather than a DAG library: there are four steps in a fixed order.

Each step looks at what is there, not at what this run did, and does only what
is missing:

  1. SUSEP has a dump that we don't: check it and store its zip in the bucket.
  2. The fact table doesn't have the newest zip of the bucket: load it.
  3. Nor do the other tables: load them (``src/bronze/unzip_tables.py``).
  4. The marts are older than the tables, or come from another version of the
     dbt project: build them (``src/state/marts_build.py``).

So a run with nothing to do takes a minute, and the next run finishes whatever
a failed one left undone. When SUSEP is down, or its dump is refused, the other
steps still go ahead. What went wrong is e-mailed at the end, and so are the
dbt tests that found something without stopping the build.

dbt is invoked via subprocess (not the programmatic Python API) because
``dbt-core``'s Python interface is not a stable public contract, whereas
the CLI's exit code and the files it writes are. Env vars are passed through
explicitly so the BQ profile (``profiles.yml``) resolves against the current
`.env`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from textwrap import shorten
from typing import Any

import structlog

from src.agent.emailer import send_notice
from src.bronze.unzip_tables import refresh_tables
from src.bronze.unzip_to_parquet import download_day, run_bronze_build
from src.config import get_settings
from src.ingestion.downloader import run_raw_ingest
from src.ingestion.notice import Outcome, write_notice
from src.loaders.bq_loader import is_loaded, run_bronze_load
from src.state.marts_build import marts_are_current, read_marts, stamp_marts
from src.storage import gcs

log = structlog.get_logger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DBT_DIR = _REPO_ROOT / "dbt"
_DBT_RESULTS = _DBT_DIR / "target" / "run_results.json"


def _configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            # Never the formatter of rich, the default if it gets installed: it prints
            # local variables, the keys in our settings among them, and the logs of
            # GitHub Actions are public.
            structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback),
        ]
    )


def _load_fact(*, new_dump: bool) -> None:
    """Load the newest zip, if it is new or an earlier run stored it and got no further."""
    newest = gcs.newest_object(get_settings().gcs_data_bucket, "raw/")
    if newest is None:
        return
    if not new_dump and is_loaded(download_day(newest)):
        return
    bronze = run_bronze_build(newest)
    log.info("main.bronze.done", **bronze)
    load = run_bronze_load(str(bronze["bronze_gcs_uri"]))
    log.info("main.load.done", **load)


def _run_dbt_build() -> dict[str, int]:
    """Invoke ``dbt build`` as a subprocess with the repo-local profile.

    Returns the tests that only warn and found something, with how many rows.
    """
    settings = get_settings()
    env = {
        **os.environ,
        "GCP_PROJECT_ID": settings.gcp_project_id,
        "GCP_BQ_DATASET_BRONZE": settings.gcp_bq_dataset_bronze,
        "GCP_BQ_DATASET_STAGING": settings.gcp_bq_dataset_staging,
    }
    cmd = [
        "uv",
        "run",
        "dbt",
        "build",
        "--project-dir",
        str(_DBT_DIR),
        "--profiles-dir",
        str(_DBT_DIR),
    ]
    log.info("main.dbt.build.start", cmd=" ".join(cmd))
    _DBT_RESULTS.unlink(missing_ok=True)  # an old one would speak for this build
    result = subprocess.run(cmd, env=env, cwd=_REPO_ROOT, check=False)  # noqa: S603
    if result.returncode != 0:
        broken = [
            f"{_node(entry)} ({shorten(entry['message'] or '', 200)})"
            for entry in _dbt_results("error", "fail")
        ]
        raise RuntimeError(f"dbt build failed: {'; '.join(broken) or 'see its log'}")
    stamp_marts(_DBT_DIR)
    warnings = {_node(entry): int(entry["failures"]) for entry in _dbt_results("warn")}
    log.info("main.dbt.build.ok", warnings=warnings)
    return warnings


def _dbt_results(*statuses: str) -> list[dict[str, Any]]:
    """What dbt wrote about the nodes that ended in one of ``statuses``."""
    if not _DBT_RESULTS.is_file():
        return []
    entries = json.loads(_DBT_RESULTS.read_text(encoding="utf-8"))["results"]
    return [entry for entry in entries if entry["status"] in statuses]


def _node(entry: dict[str, Any]) -> str:
    """'fct_uf' out of 'model.susep_ses.fct_uf'."""
    return str(entry["unique_id"]).split(".")[2]


def run(*, accept_changes: bool = False) -> Outcome:
    """Execute the full pipeline once. Doesn't raise: failures are in ``problems``.

    ``accept_changes`` loads files that don't look like the ones before, which
    are refused otherwise (see ``src/ingestion/guard.py``).
    """
    _configure_logging()
    log.info("main.start", accept_changes=accept_changes)
    outcome = Outcome()

    try:
        raw = run_raw_ingest(accept_changes=accept_changes)
        log.info("main.raw.done", **raw)
        new_dump = raw["status"] == "ingested"
    except Exception as error:
        log.exception("main.raw.failed")
        outcome.problems.append(str(error))
        new_dump = False

    try:
        outcome.before = read_marts()
        _load_fact(new_dump=new_dump)
        tables = refresh_tables(accept_changes=accept_changes)
        log.info("main.tables.done", loaded=tables.loaded, failed=tables.failed)
        if tables.failed:
            # The marts don't wait for these: they keep the last good load.
            names = ", ".join(tables.failed)
            outcome.problems.append(f"tables not loaded from the newest zip: {names}")
        if marts_are_current(_DBT_DIR):
            log.info("main.short_circuit", reason="the marts have the newest data and project")
        else:
            outcome.half_built = True
            outcome.warnings = _run_dbt_build()
            outcome.half_built = False
            outcome.after = read_marts()
    except Exception as error:
        log.exception("main.failed")
        outcome.problems.append(str(error))
    return outcome


def _emit_github_output(outcome: Outcome) -> None:
    """Tell the next step of the workflow if the marts are new (no-op locally)."""
    gh_output = os.environ.get("GITHUB_OUTPUT")
    if gh_output:
        with open(gh_output, "a", encoding="utf-8") as fh:
            fh.write(f"rebuilt={'true' if outcome.after else 'false'}\n")


def _log_url() -> str:
    """The page of this run on GitHub Actions; empty anywhere else."""
    env = os.environ
    if "GITHUB_RUN_ID" not in env:
        return ""
    repository = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}"
    return f"{repository}/actions/runs/{env['GITHUB_RUN_ID']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.main")
    parser.add_argument(
        "--accept-changes",
        action="store_true",
        help="load SUSEP's files even if they changed the history or came smaller",
    )
    args = parser.parse_args(argv)

    outcome = run(accept_changes=args.accept_changes)
    _emit_github_output(outcome)
    # Skipped when e-mail isn't configured, e.g. in local runs. Asking for the
    # report is the workflow's job: it needs the Actions API, which isn't for here.
    notice = write_notice(outcome, _log_url())
    if notice:
        send_notice(*notice)

    print(f"[main] rebuilt={bool(outcome.after)} data={outcome.after or outcome.before}")
    for problem in outcome.problems:
        print(f"[main] ERROR: {problem}", file=sys.stderr)
    return 1 if outcome.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
