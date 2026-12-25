from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

import src.agent.sdk_tools as sdk_tools
from src.agent.pulse import read_pulse


@pytest.fixture(autouse=True)
def _own_log() -> Iterator[None]:
    sdk_tools.reset_query_log()
    yield
    sdk_tools.reset_query_log()


def test_the_pulse_is_read_from_the_marts_and_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run_sql(sql: str) -> dict[str, Any]:
        rows = [{"linha": "Crédito"}] if "WHERE alerta" in sql else [{"linha": "Rural"}] * 2
        return {"rows": rows, "row_count": len(rows), "bytes_processed": 1, "cache_hit": False}

    monkeypatch.setattr(sdk_tools, "run_sql", fake_run_sql)
    pulse = read_pulse(date(2026, 10, 1))

    assert (pulse.lines.number, len(pulse.lines.rows)) == (1, 2)
    assert (pulse.alerts.number, len(pulse.alerts.rows)) == (2, 1)
    assert [entry.purpose for entry in sdk_tools.get_query_log()] == [
        "Pulso: cada linha e o seu normal, até out/26",
        "Pulso: alertas de out/26",
    ]
    assert "`susep_ses_marts.fct_pulso` WHERE periodo_ref = '2026-10-01'" in pulse.lines.sql
    # 12 months against the 12 before them, and nothing later than the month
    assert "IF(periodo_ref > '2025-10-01', premio_emitido, 0)) AS atual" in pulse.lines.sql
    assert "periodo_ref > '2024-10-01' AND periodo_ref <= '2026-10-01'" in pulse.lines.sql


def test_marts_without_the_pulse_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(sql: str) -> dict[str, Any]:
        raise RuntimeError("Not found: Table susep_ses_marts.fct_pulso")

    monkeypatch.setattr(sdk_tools, "run_sql", missing)
    with pytest.raises(RuntimeError, match="fct_pulso"):
        read_pulse(date(2026, 10, 1))
