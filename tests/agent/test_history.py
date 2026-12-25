from typing import Any

import pytest

from src.agent.history import (
    build_history_digest,
    coverage_map,
    earlier_on,
    next_mode,
    read_report,
    search_reports,
    titles_about,
)
from src.agent.topics import LINES, SUBJECTS
from tests.agent._fakes import FakeStore


def test_next_mode_alternates_deterministically() -> None:
    # Empty history → first report is a broad baseline (novo ângulo).
    assert next_mode({"reports": []}) == "novo ângulo"
    # Last report was novo ângulo → flip to deep-dive, and vice-versa.
    assert next_mode({"reports": [{"stem": "2026-07-05", "mode": "novo ângulo"}]}) == "deep-dive"
    assert next_mode({"reports": [{"stem": "2026-07-05", "mode": "deep-dive"}]}) == "novo ângulo"
    # A full deck is followed by a deep-dive into it.
    assert next_mode({"reports": [{"stem": "2026-12-28", "mode": "panorama"}]}) == "deep-dive"
    # Old entries without a recorded mode bootstrap into a deep-dive.
    assert next_mode({"reports": [{"stem": "2026-07-05"}]}) == "deep-dive"
    # The LATEST stem decides — same-day reruns sort after the base stem.
    manifest = {
        "reports": [
            {"stem": "2026-07-05_2", "mode": "deep-dive"},
            {"stem": "2026-07-05", "mode": "novo ângulo"},
        ]
    }
    assert next_mode(manifest) == "novo ângulo"


_MANIFEST: dict[str, Any] = {
    "reports": [
        {"stem": "2026-05-25", "titles": ["1. Crédito Interno: LR de 82%", "2. Petróleo cede 90%"]},
        {"stem": "2026-10-05", "titles": ["1. AIG tem 31% do sinistro do 0748"]},
        {"stem": "2026-07-06", "titles": ["1. Garantia Estendida: oligopólio"]},
        {
            "stem": "2026-07-06_2",
            "edition": "curta",
            "titles": ["A Mapfre mudou o Rural"],
            "questions": ["Quanto é preço?"],
        },
        {"stem": "2026-07-13", "titles": []},
    ]
}


def test_digest_fallback_when_empty() -> None:
    assert "primeiro" in build_history_digest({})


def test_digest_has_the_latest_editions_and_what_they_left_open() -> None:
    assert build_history_digest(_MANIFEST, max_reports=3) == (
        "### 2026-10-05\n- 1. AIG tem 31% do sinistro do 0748\n\n"
        "### 2026-07-06_2 (curta)\n- A Mapfre mudou o Rural\n- Em aberto: Quanto é preço?"
    )


def test_the_map_starts_with_what_was_left_alone_for_longest() -> None:
    topics, groups = coverage_map(_MANIFEST).split("\n\n")
    rows = topics.splitlines()
    assert len(rows) == len(LINES) + len(SUBJECTS)
    assert "- Solvência: nunca" in rows
    assert [row for row in rows if not row.endswith(": nunca")] == rows[-4:]
    assert rows[-4:] == [
        "- Demais linhas: edições 1, a última 2026-05-25, “2. Petróleo cede 90%”",
        "- Garantia estendida: edições 1, a última 2026-07-06, “1. Garantia Estendida: oligopólio”",
        "- Rural: edições 1, a última 2026-07-06_2, “A Mapfre mudou o Rural”",
        "- Crédito: edições 2, a última 2026-10-05, “1. AIG tem 31% do sinistro do 0748”",
    ]
    assert groups.endswith(": AIG 1 (2026-10-05); Mapfre 1 (2026-07-06_2)")


def test_the_map_counts_editions_and_not_titles() -> None:
    entry = {"stem": "2026-12-28", "titles": ["O VGBL caiu", "O VGBL perdeu a Caixa", "Caixa sobe"]}
    text = coverage_map({"reports": [entry]})
    assert "- VGBL: edições 1, a última 2026-12-28, “O VGBL caiu”" in text
    assert text.endswith(": Caixa 1 (2026-12-28)")


@pytest.mark.parametrize(
    ("subject", "stems"),
    [
        ("Crédito", ["2026-10-05", "2026-05-25"]),  # one of them only by its code
        ("MAPFRE", ["2026-07-06_2"]),
        ("Mapfre em Crédito", []),
        ("oligopolio", ["2026-07-06"]),
        ("resseguro", []),
    ],
)
def test_titles_are_found_by_line_group_or_word(subject: str, stems: list[str]) -> None:
    assert [title.split(": ")[0] for title in titles_about(_MANIFEST, subject)] == stems


def test_every_line_in_alert_brings_its_own_past() -> None:
    assert earlier_on(_MANIFEST, ["Crédito", "Crédito", "VGBL"]) == (
        "**Crédito**\n- 2026-10-05: 1. AIG tem 31% do sinistro do 0748\n"
        "- 2026-05-25: 1. Crédito Interno: LR de 82%\n\n**VGBL**\n- nada ainda"
    )


def test_a_line_with_a_long_past_is_cut_short() -> None:
    entries = [{"stem": f"2026-12-{day}", "titles": ["O Rural subiu"]} for day in range(10, 25)]
    text = earlier_on({"reports": entries}, ["Rural"])
    assert text.splitlines()[1] == "- 2026-12-24: O Rural subiu"
    assert text.splitlines()[-1] == "- (mais 3, em `search_reports`)"
    assert len(text.splitlines()) == 1 + 12 + 1


def test_search_reports_answers_in_words() -> None:
    store = FakeStore()
    store.save_manifest(_MANIFEST)
    found = search_reports("Rural", store=store)
    assert found == "1 found, the latest first\n2026-07-06_2: A Mapfre mudou o Rural"
    assert search_reports("resseguro", store=store) == "no title mentions resseguro"


def _seed(store: FakeStore) -> None:
    store.save_manifest(
        {
            "reports": [
                {
                    "stem": "2026-05-20",
                    "report_path": "reports/2026/2026-05-20.md",
                    "queries_path": None,
                },
                {
                    "stem": "2026-05-21",
                    "report_path": "reports/2026/2026-05-21.md",
                    "queries_path": "queries/2026/2026-05-21.sql.md",
                },
            ]
        }
    )
    store.objects["reports/2026/2026-05-20.md"] = "# Report antigo\nSQL inline aqui\n"
    store.objects["reports/2026/2026-05-21.md"] = "# Report novo\nsó análise\n"
    store.objects["queries/2026/2026-05-21.sql.md"] = "## Query 1\nSELECT 1"


def test_read_report_returns_full_text() -> None:
    store = FakeStore()
    _seed(store)
    out = read_report("2026-05-20", store=store)
    assert out == "# Report antigo\nSQL inline aqui\n"


def test_read_report_appends_queries_appendix_when_present() -> None:
    store = FakeStore()
    _seed(store)
    out = read_report("2026-05-21", store=store)
    assert out.startswith("# Report novo")
    assert "## Query 1\nSELECT 1" in out


def test_read_report_validates_date_format() -> None:
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        read_report("20-05-2026", store=FakeStore())


def test_read_report_missing_report() -> None:
    with pytest.raises(FileNotFoundError):
        read_report("2026-01-01", store=FakeStore())
