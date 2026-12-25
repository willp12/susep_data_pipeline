"""What makes a new dump suspicious, and what doesn't."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from google.api_core.exceptions import NotFound

import src.ingestion.guard as guard
from src.config import Settings

Row = dict[str, str]


def _rows(month: str, insurers: int = 20, **values: str) -> list[Row]:
    """One row for each insurer, with R$ 100,50 in every amount."""
    amounts = {**dict.fromkeys(guard.AMOUNTS, "100,50"), "rvne": "-3", **values}
    return [
        {"damesano": month, "coenti": f"{n:05}", "cogrupo": "01225", "coramo": "0531", **amounts}
        for n in range(insurers)
    ]


def _csv(folder: Path, rows: list[Row]) -> Path:
    path = folder / "Ses_seguros.csv"
    lines = [";".join(rows[0]), *(";".join(row.values()) for row in rows)]
    path.write_text("\r\n".join(lines) + "\r\n", encoding="cp1252", newline="")
    return path


def test_a_file_is_read_by_month(tmp_path: Path) -> None:
    refund = _rows("202602", 1, premio_ganho="-20")
    rows = [*_rows("202601", 2), *refund, *_rows("202602", 1, premio_ganho="50,25")]
    rows[-1]["coenti"] = "09999"
    months, problems = guard.read_months(_csv(tmp_path, rows))
    assert problems == []
    assert {month: row["rows"] for month, row in months.items()} == {"202601": 2, "202602": 2}
    assert months["202601"]["desp_com"] == 201
    assert months["202602"]["premio_ganho"] == 30.25
    assert months["202602"]["premio_ganho_abs"] == 70.25


@pytest.mark.parametrize(("cell", "amount"), [("", 0), (" 7,5 ", 7.5)])
def test_an_empty_or_padded_cell_is_no_bad_number(tmp_path: Path, cell: str, amount: float) -> None:
    months, problems = guard.read_months(_csv(tmp_path, _rows("202601", 1, premio_ganho=cell)))
    assert problems == []
    assert months["202601"]["premio_ganho"] == amount


def test_an_insurer_can_be_in_two_groups_in_a_month(tmp_path: Path) -> None:
    rows = _rows("202601", 1) * 2
    rows[1] = {**rows[1], "cogrupo": "02461"}
    assert guard.read_months(_csv(tmp_path, rows))[1] == []


@pytest.mark.parametrize(
    ("rows", "problem"),
    [
        (_rows("202601", 3, premio_ganho="1.234,56"), "3 values of premio_ganho aren't numbers"),
        (_rows("202601", 1, desp_com="NaN"), "1 values of desp_com aren't numbers"),
        # Also a column that the comparison leaves out: the marts read it.
        (_rows("202601", 2, rvne="n/d"), "2 values of rvne aren't numbers"),
        ([*_rows("202601"), dict.fromkeys(_rows("")[0], "")], "1 rows have no month"),
        ([*_rows("202601"), *_rows("jan/2026", 3)], "3 rows have no month"),
        (
            [*_rows("202601"), *_rows("202601", 5, premio_ganho="7")],
            "5 rows repeat the month, insurer, group and ramo of another",
        ),
    ],
)
def test_some_files_are_wrong_whatever_came_before(
    tmp_path: Path, rows: list[Row], problem: str
) -> None:
    assert guard.read_months(_csv(tmp_path, rows))[1] == [problem]


def test_a_renamed_column_is_missed(tmp_path: Path) -> None:
    rows = [{("comissao" if k == "desp_com" else k): v for k, v in _rows("202601", 1)[0].items()}]
    assert guard.read_months(_csv(tmp_path, rows)) == ({}, ["the file has no column desp_com"])


def _month(rows: int = 1000, **amounts: float) -> dict[str, Any]:
    """A month with R$ 100 million in every amount but the given ones."""
    values = {**dict.fromkeys(guard.AMOUNTS, 100e6), **amounts}
    return {"rows": rows, **values, **{f"{k}_abs": abs(v) for k, v in values.items()}}


LAST = {"202601": _month(), "202602": _month()}


@pytest.mark.parametrize(
    "new",
    [
        LAST,
        # As in SUSEP's usual corrections, and well beyond them.
        {"202601": _month(1049, desp_com=109e6), "202602": _month(951, sinistro_ocorrido=91e6)},
        # New months that are low, as February usually is.
        {**LAST, "202603": _month(910, premio_emitido_cap=45e6), "202604": _month(830)},
    ],
)
def test_what_is_normal_goes_in(new: guard.Months) -> None:
    assert guard.compare(new, LAST) == []


@pytest.mark.parametrize(
    ("new", "problems"),
    [
        ({"202602": _month()}, ["202601 is gone"]),
        ({**LAST, "202601": _month(940)}, ["202601 went from 1,000 to 940 rows"]),
        ({**LAST, "202601": _month(1060)}, ["202601 went from 1,000 to 1,060 rows"]),
        (
            {**LAST, "202602": _month(desp_com=0), "202601": _month(premio_ganho=111e6)},
            [
                "desp_com of 202602 went from R$ 100.0 million to R$ 0.0 million",
                "premio_ganho of 202601 went from R$ 100.0 million to R$ 111.0 million",
            ],
        ),
        (
            {**LAST, "202603": _month(890)},
            ["202603 is new and has 890 rows; the month before, 1,000"],
        ),
        (
            {**LAST, "202603": _month(), "202604": _month(sinistro_ocorrido=9e6)},
            ["202604 is new and has almost no sinistro_ocorrido"],
        ),
    ],
)
def test_what_strays_is_told(new: guard.Months, problems: list[str]) -> None:
    assert guard.compare(new, LAST) == problems


def test_a_change_is_measured_against_the_whole_amount_not_the_balance() -> None:
    # Recoveries of R$ 100 million up and R$ 99 million down leave R$ 1 million,
    # and a correction of R$ 5 million is small next to them.
    last = {"202601": {**_month(receita_resseguro=1e6), "receita_resseguro_abs": 199e6}}
    new = {"202601": {**_month(receita_resseguro=6e6), "receita_resseguro_abs": 204e6}}
    assert guard.compare(new, last) == []


def test_there_is_nothing_to_compare_before_the_first_load() -> None:
    assert guard.compare({"202601": _month(), "202602": _month(10)}, {}) == []


class _FakeClient:
    """Stands in for bigquery.Client, with a table loaded on ``days``."""

    def __init__(self, days: list[str] | None, months: list[dict[str, Any]] | None = None) -> None:
        self._days, self._months = days, months or []
        self.queries: list[str] = []

    def list_partitions(self, table: str) -> list[str]:
        assert table == "proj.susep_ses_bronze.ses_seguros"
        if self._days is None:
            raise NotFound(table)
        return self._days

    def query(self, sql: str) -> Any:
        self.queries.append(sql)
        return self

    def result(self) -> list[dict[str, Any]]:
        return self._months


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "get_settings", lambda: Settings(gcp_project_id="proj"))


def test_only_the_newest_load_is_read() -> None:
    client = _FakeClient(["20261208", "20261215", "__NULL__"], [{"month": "202610", "rows": 5}])
    assert guard.last_load(client) == {"202610": {"month": "202610", "rows": 5}}  # type: ignore[arg-type]
    (sql,) = client.queries
    assert "PARSE_DATE('%Y%m%d', '20261215')" in sql


@pytest.mark.parametrize("days", [None, [], ["__NULL__"]])
def test_without_a_load_nothing_is_read(days: list[str] | None) -> None:
    client = _FakeClient(days)
    assert guard.last_load(client) == {}  # type: ignore[arg-type]
    assert client.queries == []


def _zip(folder: Path, rows: list[Row]) -> Path:
    csv = _csv(folder, rows)
    with zipfile.ZipFile(folder / "base.zip", "w") as archive:
        archive.write(csv, csv.name)
    return folder / "base.zip"


def _loaded(folder: Path, rows: list[Row]) -> Any:
    """BigQuery after a load of ``rows``."""
    months, _ = guard.read_months(_csv(folder, rows))
    return _FakeClient(["20261215"], [dict(month) for month in months.values()])


def test_a_zip_is_checked_against_the_last_load(tmp_path: Path) -> None:
    client = _loaded(tmp_path, _rows("202601"))
    guard.check_dump(_zip(tmp_path, [*_rows("202601"), *_rows("202602", 19)]), client=client)
    cut = _zip(tmp_path, [*_rows("202601"), *_rows("202602", 12)])
    with pytest.raises(guard.SuspiciousDumpError, match="--accept-changes") as refusal:
        guard.check_dump(cut, client=client)
    assert "- 202602 is new and has 12 rows; the month before, 20\n" in str(refusal.value)


def test_someone_can_accept_a_change_but_not_a_file_that_would_be_read_wrong(
    tmp_path: Path,
) -> None:
    client = _loaded(tmp_path, _rows("202601"))
    cut = _zip(tmp_path, _rows("202601", 12))
    guard.check_dump(cut, accept_changes=True, client=client)
    twice = _zip(tmp_path, [*_rows("202601"), *_rows("202601")])
    with pytest.raises(guard.SuspiciousDumpError, match="the code has to change"):
        guard.check_dump(twice, accept_changes=True, client=client)


def test_the_error_shows_the_first_ten_problems() -> None:
    text = str(guard.SuspiciousDumpError([f"2026{n:02} is gone" for n in range(1, 13)], "Look."))
    assert text.endswith("- 202610 is gone\n- and 2 more\nLook.")
    assert "202611" not in text
    assert "more" not in str(guard.SuspiciousDumpError(["202601 is gone"] * 10, "Look."))
