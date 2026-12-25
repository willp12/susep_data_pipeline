"""The orchestrator: each run does what is missing, and tells how it ended.

The steps are faked. The fakes keep the state that the real ones look at: which
dumps the bucket has, which one the fact table has, and what the marts were
built from.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.main as m
from src.bronze.unzip_tables import Refresh
from src.ingestion.notice import Outcome
from src.state.marts_build import MartsData


class _World:
    """SUSEP, the bucket and BigQuery, after a good run on December 7."""

    def __init__(self) -> None:
        self.dump: date | None = None  # the one SUSEP has and we don't
        self.bucket = [date(2026, 12, 7)]
        self.fact = {date(2026, 12, 7)}
        self.marts = MartsData(date(2026, 9, 1), date(2026, 12, 7))
        self.stale = False  # the marts are older than the tables or the dbt project
        self.broken: set[str] = set()  # steps that fail
        self.calls: list[str] = []
        self.accepted: list[bool] = []

    def _call(self, step: str) -> None:
        self.calls.append(step)
        if step in self.broken:
            raise RuntimeError(f"{step} broke")

    def ingest(self, *, accept_changes: bool) -> dict[str, str]:
        self.accepted.append(accept_changes)
        self._call("susep")
        if self.dump is None:
            return {"status": "no_change"}
        self.bucket.append(self.dump)
        self.dump = None
        return {"status": "ingested"}

    def newest(self, bucket: str, prefix: str) -> str | None:
        return f"gs://{bucket}/{prefix}{max(self.bucket)}/x.zip" if self.bucket else None

    def bronze(self, uri: str) -> dict[str, str]:
        self._call("bronze")
        return {"bronze_gcs_uri": uri}

    def load(self, uri: str) -> dict[str, str]:
        self._call("load")
        self.fact.add(m.download_day(uri))
        self.stale = True
        return {}

    def tables(self, *, accept_changes: bool) -> Refresh:
        self.accepted.append(accept_changes)
        return Refresh([], ["ses_uf"] if "ses_uf" in self.broken else [])

    def dbt(self) -> dict[str, int]:
        # The fact table is the first to be replaced, so a build that fails later
        # leaves it new, and the marts on top of it old.
        self.marts = MartsData(date(2026, 10, 1), max(self.fact))
        self._call("dbt")
        self.stale = False
        return {"assert_names": 2}


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    world = _World()
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(m, "run_raw_ingest", world.ingest)
    monkeypatch.setattr(m.gcs, "newest_object", world.newest)
    monkeypatch.setattr(m, "is_loaded", lambda day: day in world.fact)
    monkeypatch.setattr(m, "run_bronze_build", world.bronze)
    monkeypatch.setattr(m, "run_bronze_load", world.load)
    monkeypatch.setattr(m, "refresh_tables", world.tables)
    monkeypatch.setattr(m, "marts_are_current", lambda dbt_dir: not world.stale)
    monkeypatch.setattr(m, "read_marts", lambda: world.marts)
    monkeypatch.setattr(m, "_run_dbt_build", world.dbt)
    return world


_MONDAY = date(2026, 12, 14)


def test_nothing_new_does_nothing(world: _World) -> None:
    outcome = m.run()
    assert world.calls == ["susep"]
    assert (outcome.after, outcome.problems) == (None, [])


def test_a_new_dump_goes_all_the_way(world: _World) -> None:
    world.dump = _MONDAY
    outcome = m.run()
    assert world.calls == ["susep", "bronze", "load", "dbt"]
    assert outcome == Outcome(
        before=MartsData(date(2026, 9, 1), date(2026, 12, 7)),
        after=MartsData(date(2026, 10, 1), _MONDAY),
        warnings={"assert_names": 2},
    )


def test_a_second_dump_on_the_same_day_replaces_the_first(world: _World) -> None:
    # SUSEP has regenerated its file in the afternoon, too.
    world.dump = date(2026, 12, 7)
    m.run()
    assert world.calls == ["susep", "bronze", "load", "dbt"]


def test_a_changed_dbt_project_does_not_wait_for_a_dump(world: _World) -> None:
    world.stale = True
    m.run()
    assert world.calls == ["susep", "dbt"]


@pytest.mark.parametrize("step", ["bronze", "load", "dbt"])
def test_the_next_run_finishes_what_a_failed_one_left(world: _World, step: str) -> None:
    world.dump = _MONDAY
    world.broken = {step}
    failed = m.run()
    assert failed.problems == [f"{step} broke"]
    assert failed.after is None  # nothing that the report could use
    assert failed.half_built is (step == "dbt")

    # SUSEP has nothing new for the second run: the zip is already in the bucket.
    world.broken = set()
    world.calls.clear()
    outcome = m.run()
    assert outcome.problems == []
    assert outcome.after == MartsData(date(2026, 10, 1), _MONDAY)
    assert world.calls == ["susep", *(["dbt"] if step == "dbt" else ["bronze", "load", "dbt"])]


def test_susep_being_down_does_not_hold_the_rest(world: _World) -> None:
    world.broken = {"susep"}
    world.stale = True
    outcome = m.run()
    assert world.calls == ["susep", "dbt"]
    assert outcome.problems == ["susep broke"]


def test_every_problem_is_told(world: _World) -> None:
    world.broken = {"susep", "dbt"}
    world.stale = True
    assert m.run().problems == ["susep broke", "dbt broke"]


def test_a_table_that_fails_does_not_hold_the_marts_nor_the_report(world: _World) -> None:
    world.dump = _MONDAY
    world.broken = {"ses_uf"}
    outcome = m.run()
    assert outcome.after == MartsData(date(2026, 10, 1), _MONDAY)
    assert outcome.problems == ["tables not loaded from the newest zip: ses_uf"]


def test_an_empty_bucket_is_not_a_failure_of_the_load(world: _World) -> None:
    world.bucket.clear()
    world.broken = {"susep"}
    assert m.run().problems == ["susep broke"]


@pytest.mark.parametrize(("argv", "accepted"), [([], False), (["--accept-changes"], True)])
def test_only_the_flag_lets_in_what_the_steps_would_refuse(
    world: _World, argv: list[str], accepted: bool
) -> None:
    assert m.main(argv) == 0
    assert world.accepted == [accepted, accepted]


# --- dbt ---


@pytest.fixture
def dbt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """A dbt that leaves ``results`` behind and ends with ``code``."""
    fake = SimpleNamespace(code=0, results=None, stamps=[])
    results = tmp_path / "run_results.json"
    results.write_text('{"results": [{"status": "error"}]}', encoding="utf-8")  # another run's

    def run(cmd: list[str], **_: Any) -> SimpleNamespace:
        if fake.results is not None:
            results.write_text(json.dumps({"results": fake.results}), encoding="utf-8")
        return SimpleNamespace(returncode=fake.code)

    monkeypatch.setattr(m, "_DBT_RESULTS", results)
    monkeypatch.setattr(m.subprocess, "run", run)
    monkeypatch.setattr(m, "stamp_marts", fake.stamps.append)
    return fake


def _entry(name: str, status: str, failures: int = 0, message: str | None = None) -> dict[str, Any]:
    return {"unique_id": name, "status": status, "failures": failures, "message": message}


def test_a_good_build_is_stamped_and_returns_its_warnings(dbt: SimpleNamespace) -> None:
    dbt.results = [
        _entry("model.susep_ses.fct_uf", "success"),
        _entry("test.susep_ses.assert_names", "warn", 5),
        _entry("test.susep_ses.unique_fct.a1b2", "pass"),
    ]
    assert m._run_dbt_build() == {"assert_names": 5}
    assert len(dbt.stamps) == 1


def test_a_failed_build_names_what_broke_and_is_not_stamped(dbt: SimpleNamespace) -> None:
    dbt.code = 1
    dbt.results = [
        _entry("model.susep_ses.fct_uf", "error", message="Database Error\n  no such column"),
        _entry("test.susep_ses.unique_fct.a1b2", "fail", 3, "Got 3 results"),
        _entry("test.susep_ses.assert_names", "warn", 5),
        _entry("model.susep_ses.fct_pulso", "skipped"),
    ]
    with pytest.raises(RuntimeError) as failure:
        m._run_dbt_build()
    assert str(failure.value) == (
        "dbt build failed: fct_uf (Database Error no such column); unique_fct (Got 3 results)"
    )
    # A stamp on a failed build would hide the stale marts from the next run.
    assert dbt.stamps == []


def test_a_dbt_that_did_not_start_is_not_blamed_on_the_last_run(dbt: SimpleNamespace) -> None:
    dbt.code = 2
    with pytest.raises(RuntimeError, match="see its log"):
        m._run_dbt_build()


# --- what the run tells the workflow and the owner ---


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(m, "send_notice", lambda subject, text: sent.append((subject, text)))
    return sent


_BEFORE = MartsData(date(2026, 9, 1), date(2026, 12, 7))
_AFTER = MartsData(date(2026, 10, 1), date(2026, 12, 14))


@pytest.mark.parametrize(
    ("outcome", "code", "rebuilt", "subject"),
    [
        (Outcome(_BEFORE), 0, "false", None),
        (Outcome(_BEFORE, _AFTER), 0, "true", "dados de 10/2026"),
        # Rebuilt with the same data: after a failed build, or a change in dbt.
        (Outcome(_AFTER, _AFTER), 0, "true", None),
        (Outcome(_BEFORE, problems=["SUSEP is down"]), 1, "false", "problema"),
        # The report still goes out, even if the run ends in red.
        (Outcome(_BEFORE, _AFTER, problems=["ses_uf not loaded"]), 1, "true", "problema"),
    ],
    ids=["nothing new", "new month", "same data", "failure", "table left behind"],
)
def test_the_end_of_a_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sent: list[tuple[str, str]],
    outcome: Outcome,
    code: int,
    rebuilt: str,
    subject: str | None,
) -> None:
    gh_output = tmp_path / "gh_output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.example")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dona/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setattr(m, "run", lambda **_: outcome)

    assert m.main([]) == code
    assert gh_output.read_text(encoding="utf-8") == f"rebuilt={rebuilt}\n"
    assert len(sent) == (subject is not None)
    if subject:
        assert subject in sent[0][0]
        assert "https://github.example/dona/repo/actions/runs/42" in sent[0][1]


def test_outside_of_github_there_is_no_output_and_no_link(
    monkeypatch: pytest.MonkeyPatch, sent: list[tuple[str, str]]
) -> None:
    for name in ("GITHUB_OUTPUT", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(m, "run", lambda **_: Outcome(_BEFORE, problems=["SUSEP is down"]))
    assert m.main([]) == 1
    assert "Detalhes" not in sent[0][1]


def test_the_log_never_shows_local_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    # The settings, with the keys in them, are a local variable of most steps, and
    # the logs of GitHub Actions are public. structlog prints local variables by
    # default when rich is installed.
    asked: dict[str, Any] = {}
    monkeypatch.setattr(m.structlog, "configure", lambda **_: None)
    monkeypatch.setattr(m.structlog.dev, "ConsoleRenderer", lambda **options: asked.update(options))
    m._configure_logging()
    assert asked == {"exception_formatter": m.structlog.dev.plain_traceback}
