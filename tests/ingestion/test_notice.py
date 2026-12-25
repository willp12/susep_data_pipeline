"""The e-mail about a load goes out only when a person has something to do or to know."""

from __future__ import annotations

from datetime import date

import pytest

from src.ingestion.notice import Outcome, write_notice
from src.state.marts_build import MartsData

_OLD = MartsData(date(2026, 9, 1), date(2026, 12, 7))
_SAME_MONTH = MartsData(date(2026, 9, 1), date(2026, 12, 14))
_NEW = MartsData(date(2026, 10, 1), date(2026, 12, 14))


@pytest.mark.parametrize("after", [_OLD, _SAME_MONTH], ids=["nothing new", "same months again"])
def test_an_ordinary_week_sends_nothing(after: MartsData) -> None:
    assert write_notice(Outcome(before=_OLD, after=after)) is None


@pytest.mark.parametrize("before", [_OLD, None], ids=["a month more", "first load"])
def test_a_new_month_is_announced(before: MartsData | None) -> None:
    notice = write_notice(Outcome(before=before, after=_NEW))
    assert notice is not None
    subject, text = notice
    assert subject == "SUSEP SES: dados de 10/2026 carregados"
    assert "O relatório completo sai em seguida" in text


def test_a_failure_says_what_broke_and_what_readers_get_meanwhile() -> None:
    outcome = Outcome(before=_OLD, problems=["SUSEP's page failed 5 times", "dbt build failed"])
    notice = write_notice(outcome, "https://github.example/runs/1")
    assert notice == (
        "SUSEP SES: problema na carga de dados",
        """\
O que deu errado:
- SUSEP's page failed 5 times
- dbt build failed

Os relatórios estão com dados até 09/2026, carregados em 07/12/2026.

A carga roda de novo sozinha na próxima data agendada e retoma de onde parou.

Detalhes: https://github.example/runs/1""",
    )


def test_a_dbt_that_failed_halfway_holds_the_report() -> None:
    notice = write_notice(Outcome(before=_OLD, half_built=True, problems=["dbt build failed"]))
    assert notice is not None
    assert "o relatório não sai até uma carga terminar bem" in notice[1]
    assert "Os relatórios estão com dados" not in notice[1]  # nobody knows what they have


def test_a_failure_before_the_first_load_has_no_date_to_give() -> None:
    notice = write_notice(Outcome(problems=["SUSEP's page failed 5 times"]))
    assert notice is not None
    assert "Os relatórios" not in notice[1]


def test_a_table_left_behind_does_not_hide_the_date_of_the_new_data() -> None:
    outcome = Outcome(before=_OLD, after=_NEW, problems=["ses_uf not loaded"], warnings={"a": 1})
    notice = write_notice(outcome)
    assert notice is not None
    assert notice[0] == "SUSEP SES: problema na carga de dados"
    assert "dados até 10/2026, carregados em 14/12/2026" in notice[1]
    assert "- a: 1 linha" in notice[1]


@pytest.mark.parametrize(
    ("after", "warnings", "subject"),
    [
        (_SAME_MONTH, {"a": 1}, "dados carregados, com 1 aviso"),
        (_SAME_MONTH, {"a": 1, "b": 5}, "dados carregados, com 2 avisos"),
        (_NEW, {"a": 1}, "dados de 10/2026 carregados, com 1 aviso"),
    ],
)
def test_dbt_warnings_reach_a_person(
    after: MartsData, warnings: dict[str, int], subject: str
) -> None:
    notice = write_notice(Outcome(before=_OLD, after=after, warnings=warnings))
    assert notice is not None
    assert notice[0] == f"SUSEP SES: {subject}"
    assert "- a: 1 linha\n" in notice[1]
    assert ("- b: 5 linhas\n" in notice[1]) is ("b" in warnings)
    assert "dbt show --select" in notice[1]
