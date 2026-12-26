"""Publish an edition to the GCS reports bucket, the source of truth.

Layout in the bucket:

    manifest.json                      # index: one entry per published edition
    decks/2026/2026-12-28.pptx         # the deck, editable
    decks/2026/2026-12-28.pdf          # the same pages, for reading
    decks/2026/2026-12-28.json         # the same content, plus its tests and query rows
    reports/2026/2026-12-28.md         # the same content as text
    queries/2026/2026-12-28.sql.md     # SQL appendix
    logs/2026/2026-12-28.jsonl         # structured run log

The manifest carries the titles of every edition, so building the history digest
costs one small GET instead of downloading them all. Nothing locks it: the
insights workflow runs one edition at a time, and that is what makes a plain
read-modify-write safe.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

# google-cloud-storage ships no py.typed marker; importing the submodule
# directly lets mypy fall back to ignore_missing_imports in every env.
import google.cloud.storage as storage
import structlog

from src.config import get_settings

log = structlog.get_logger(__name__)

MANIFEST_PATH = "manifest.json"

# Manifest key -> folder in the bucket, file suffix and content type.
ARTIFACTS = {
    "report_path": ("reports", ".md", "text/markdown"),
    "queries_path": ("queries", ".sql.md", "text/markdown"),
    "log_path": ("logs", ".jsonl", "application/jsonl"),
    "pptx_path": (
        "decks",
        ".pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    "pdf_path": ("decks", ".pdf", "application/pdf"),
    "deck_path": ("decks", ".json", "application/json"),
}


class ReportStore:
    """Thin wrapper over the GCS bucket holding the published reports."""

    def __init__(
        self,
        bucket_name: str | None = None,
        client: storage.Client | None = None,
    ) -> None:
        settings = get_settings()
        self.bucket_name = bucket_name or settings.gcp_reports_bucket
        if not self.bucket_name:
            raise RuntimeError(
                "Reports bucket not configured — set GCP_PROJECT_ID (or "
                "GCP_REPORTS_BUCKET) in .env, then run 'cd infra && terraform apply'."
            )
        self._client = client or storage.Client(project=settings.gcp_project_id or None)
        self._bucket = self._client.bucket(self.bucket_name)

    def exists(self, path: str) -> bool:
        return bool(self._bucket.blob(path).exists())

    def download_text(self, path: str) -> str:
        return str(self._bucket.blob(path).download_as_text())

    def upload(self, path: str, content: bytes, content_type: str) -> None:
        self._bucket.blob(path).upload_from_string(content, content_type=content_type)

    def load_manifest(self) -> dict[str, Any]:
        if not self.exists(MANIFEST_PATH):
            return {"reports": []}
        return dict(json.loads(self.download_text(MANIFEST_PATH)))

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        text = json.dumps(manifest, ensure_ascii=False, indent=2)
        self.upload(MANIFEST_PATH, text.encode("utf-8"), "application/json")


def object_path(artifact: str, stem: str) -> str:
    """Where one file of an edition lives in the bucket."""
    folder, suffix, _ = ARTIFACTS[artifact]
    return f"{folder}/{stem[:4]}/{stem}{suffix}"


def reserve_stem(report_date: date, manifest: dict[str, Any]) -> str:
    """Pick the next non-clobbering stem for the date, against the manifest.

    Mirrors the old filesystem rule: first run of a day is `YYYY-MM-DD`,
    same-day reruns get `_2`, `_3`, … The manifest (not the local fs, which is
    ephemeral in CI) is what knows which stems already exist.
    """
    taken = {entry["stem"] for entry in manifest.get("reports", [])}
    base = report_date.isoformat()
    stem = base
    suffix = 2
    while stem in taken:
        stem = f"{base}_{suffix}"
        suffix += 1
    return stem


def publish_run(
    store: ReportStore,
    *,
    stem: str,
    report_date: date,
    files: Mapping[str, Path],
    facts: Mapping[str, Any],
) -> dict[str, Any]:
    """Upload the files of one edition, then add it to the manifest.

    ``files`` maps manifest keys to local files; what a run didn't produce (a
    PDF that failed, say) is recorded as null. ``facts`` goes into the entry as
    it is. The manifest is read again here, so the gap between reading and
    writing it stays small. Returns the entry.
    """
    entry: dict[str, Any] = {
        "stem": stem,
        "date": report_date.isoformat(),
        **{key: object_path(key, stem) if key in files else None for key in ARTIFACTS},
        **facts,
        "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    for key, file in files.items():
        store.upload(entry[key], file.read_bytes(), ARTIFACTS[key][2])

    manifest = store.load_manifest()
    manifest.setdefault("reports", []).append(entry)
    store.save_manifest(manifest)

    log.info(
        "agent.publish.ok",
        bucket=store.bucket_name,
        paths=[entry[key] for key in files],
    )
    return entry
