"""Tests for the pipeline orchestrator's outcome surfacing (src.main).

The pipeline steps are monkeypatched; these check that run() reports the
right {status, period} and that main() emits GitHub step outputs + fires the
ingest e-mail only on a new period.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import src.main as m
from src.bronze.unzip_tables import Refresh


@pytest.fixture(autouse=True)
def _tables_are_current(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "refresh_tables", lambda **_: Refresh([], []))


def test_run_short_circuits_on_no_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        m, "run_raw_ingest", lambda **_: {"status": "no_change", "period": "202602", "gcs_uri": ""}
    )
    monkeypatch.setattr(m, "marts_are_current", lambda dbt_dir: True)
    # Downstream steps must NOT run on no_change.
    monkeypatch.setattr(m, "run_bronze_build", lambda uri: pytest.fail("bronze ran"))
    monkeypatch.setattr(m, "_run_dbt_build", lambda: pytest.fail("dbt ran"))

    outcome = m.run()
    assert outcome == {"status": "no_change", "period": "202602"}


def test_run_rebuilds_marts_when_dbt_changed_without_new_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A merged change to a model or a seed must not wait for the next dump.
    calls: list[str] = []
    monkeypatch.setattr(
        m, "run_raw_ingest", lambda **_: {"status": "no_change", "period": "202602", "gcs_uri": ""}
    )
    monkeypatch.setattr(m, "marts_are_current", lambda dbt_dir: False)
    monkeypatch.setattr(m, "run_bronze_build", lambda uri: pytest.fail("bronze ran"))
    monkeypatch.setattr(m, "_run_dbt_build", lambda: calls.append("dbt"))

    # Still 'no_change': no new period, so no e-mail and no extra report.
    assert m.run() == {"status": "no_change", "period": "202602"}
    assert calls == ["dbt"]


def test_run_rebuilds_marts_when_a_table_was_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    # As in the first run after a table joins the pipeline: SUSEP has nothing
    # new, and the dbt project may have been built already.
    calls: list[str] = []
    monkeypatch.setattr(
        m, "run_raw_ingest", lambda **_: {"status": "no_change", "period": "202602", "gcs_uri": ""}
    )
    monkeypatch.setattr(m, "marts_are_current", lambda dbt_dir: True)
    monkeypatch.setattr(m, "refresh_tables", lambda **_: Refresh(["ses_uf"], []))
    monkeypatch.setattr(m, "_run_dbt_build", lambda: calls.append("dbt"))

    assert m.run()["status"] == "no_change"
    assert calls == ["dbt"]


def test_run_full_pipeline_on_ingested(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        m,
        "run_raw_ingest",
        lambda **_: {"status": "ingested", "period": "202603", "gcs_uri": "gs://b/raw/x.zip"},
    )
    monkeypatch.setattr(
        m, "run_bronze_build", lambda uri: calls.append("bronze") or {"bronze_gcs_uri": "gs://b/p"}
    )
    monkeypatch.setattr(m, "run_bronze_load", lambda uri: calls.append("load") or {})
    monkeypatch.setattr(
        m, "refresh_tables", lambda **_: calls.append("tables") or Refresh(["ses_uf"], [])
    )
    monkeypatch.setattr(m, "_run_dbt_build", lambda: calls.append("dbt"))

    outcome = m.run()
    assert outcome == {"status": "ingested", "period": "202603"}
    assert calls == ["bronze", "load", "tables", "dbt"]


def test_a_table_that_fails_does_not_hold_back_the_marts_but_fails_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        m,
        "run_raw_ingest",
        lambda **_: {"status": "ingested", "period": "202603", "gcs_uri": "gs://b/raw/x.zip"},
    )
    monkeypatch.setattr(m, "run_bronze_build", lambda uri: {"bronze_gcs_uri": "gs://b/p"})
    monkeypatch.setattr(m, "run_bronze_load", lambda uri: {})
    monkeypatch.setattr(m, "refresh_tables", lambda **_: Refresh(["ses_cias"], ["ses_uf"]))
    monkeypatch.setattr(m, "_run_dbt_build", lambda: calls.append("dbt"))

    with pytest.raises(RuntimeError, match="ses_uf"):
        m.run()
    assert calls == ["dbt"]


@pytest.mark.parametrize(("returncode", "stamped"), [(0, True), (1, False)])
def test_marts_are_stamped_only_after_a_good_build(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stamped: bool
) -> None:
    # A stamp on a failed build would hide the stale marts from the next run.
    stamps: list[Path] = []
    monkeypatch.setattr(
        m.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=returncode)
    )
    monkeypatch.setattr(m, "stamp_marts", stamps.append)
    if stamped:
        m._run_dbt_build()
    else:
        with pytest.raises(RuntimeError, match="dbt build failed"):
            m._run_dbt_build()
    assert bool(stamps) is stamped


def test_main_emits_github_output_and_notifies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh_output = tmp_path / "gh_output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setattr(m, "run", lambda **_: {"status": "ingested", "period": "202603"})
    notified: list[str] = []
    monkeypatch.setattr(
        m, "send_ingest_notification", lambda *, period: notified.append(period) or "sent"
    )

    rc = m.main([])
    assert rc == 0
    written = gh_output.read_text(encoding="utf-8")
    assert "status=ingested" in written
    assert "period=202603" in written
    assert notified == ["202603"]


def test_main_no_notify_on_no_change(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out.txt"))
    monkeypatch.setattr(m, "run", lambda **_: {"status": "no_change", "period": ""})
    monkeypatch.setattr(
        m, "send_ingest_notification", lambda **kw: pytest.fail("notified on no_change")
    )

    assert m.main([]) == 0


def test_main_returns_1_on_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*, accept_changes: bool) -> dict[str, str]:
        raise RuntimeError("pipeline blew up")

    monkeypatch.setattr(m, "run", boom)
    assert m.main([]) == 1


@pytest.mark.parametrize(("argv", "accepted"), [([], False), (["--accept-changes"], True)])
def test_only_the_flag_lets_in_what_the_steps_would_refuse(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], accepted: bool
) -> None:
    seen: list[bool] = []

    def ingest(*, accept_changes: bool) -> dict[str, str]:
        seen.append(accept_changes)
        return {"status": "no_change", "period": "202602", "gcs_uri": ""}

    def refresh(*, accept_changes: bool) -> Refresh:
        seen.append(accept_changes)
        return Refresh([], [])

    monkeypatch.setattr(m, "run_raw_ingest", ingest)
    monkeypatch.setattr(m, "refresh_tables", refresh)
    monkeypatch.setattr(m, "marts_are_current", lambda dbt_dir: True)
    assert m.main(argv) == 0
    assert seen == [accepted, accepted]


def test_emit_github_output_noop_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    # Must not raise when not running under Actions.
    m._emit_github_output({"status": "ingested", "period": "202603"})


def test_emit_github_output_drops_malformed_period(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh_output = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    # A scraped period that isn't YYYYMM (here carrying shell metacharacters and
    # a newline that could inject an extra output) must be dropped, not written.
    m._emit_github_output({"status": "ingested", "period": "202604$(whoami)\nstatus=hacked"})
    written = gh_output.read_text(encoding="utf-8")
    assert "status=ingested" in written
    assert "period=\n" in written  # emitted empty
    assert "whoami" not in written
    assert "status=hacked" not in written


def test_emit_github_output_keeps_valid_period(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh_output = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    m._emit_github_output({"status": "ingested", "period": "202604"})
    assert "period=202604" in gh_output.read_text(encoding="utf-8")
