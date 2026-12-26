import json
from datetime import date
from pathlib import Path

from src.agent.publisher import object_path, publish_run, reserve_stem
from tests.agent._fakes import FakeStore


def test_paths_are_year_partitioned() -> None:
    assert object_path("report_path", "2026-06-09") == "reports/2026/2026-06-09.md"
    assert object_path("queries_path", "2026-06-09_2") == "queries/2026/2026-06-09_2.sql.md"
    assert object_path("log_path", "2026-06-09") == "logs/2026/2026-06-09.jsonl"
    assert object_path("pptx_path", "2026-06-09") == "decks/2026/2026-06-09.pptx"


def test_reserve_stem_suffixes_same_day_runs() -> None:
    manifest = {"reports": [{"stem": "2026-06-09"}, {"stem": "2026-06-09_2"}]}
    assert reserve_stem(date(2026, 6, 9), manifest) == "2026-06-09_3"
    assert reserve_stem(date(2026, 6, 10), manifest) == "2026-06-10"
    assert reserve_stem(date(2026, 6, 9), {"reports": []}) == "2026-06-09"


def _publish(store: FakeStore, stem: str, folder: Path) -> dict[str, object]:
    text, deck = folder / "x.md", folder / "x.pptx"
    text.write_text("sinistralidade", encoding="utf-8")
    deck.write_bytes(b"\x50\x4b")
    return publish_run(
        store,
        stem=stem,
        report_date=date.fromisoformat(stem[:10]),
        files={"report_path": text, "pptx_path": deck},
        facts={"edition": "curta", "titles": ["Subiu"]},
    )


def test_publish_uploads_the_files_and_adds_the_entry(tmp_path: Path) -> None:
    store = FakeStore()
    entry = _publish(store, "2026-06-09", tmp_path)

    assert store.download_text("reports/2026/2026-06-09.md") == "sinistralidade"
    assert store.objects["decks/2026/2026-06-09.pptx"] == b"\x50\x4b"
    assert entry["edition"] == "curta"
    assert entry["titles"] == ["Subiu"]
    assert entry["pdf_path"] is None  # this run made none
    assert entry["published_at"]
    assert store.load_manifest()["reports"] == [json.loads(json.dumps(entry))]


def test_publish_appends_to_the_manifest(tmp_path: Path) -> None:
    store = FakeStore()
    for stem in ("2026-06-08", "2026-06-09"):
        _publish(store, stem, tmp_path)
    assert [e["stem"] for e in store.load_manifest()["reports"]] == ["2026-06-08", "2026-06-09"]
