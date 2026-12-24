"""Test doubles for the agent modules."""

from __future__ import annotations

from src.agent.publisher import ReportStore


class FakeStore(ReportStore):
    """In-memory ReportStore: overrides the blob I/O, inherits manifest logic."""

    def __init__(self) -> None:
        self.bucket_name = "fake-bucket"
        self.objects: dict[str, str | bytes] = {}

    def exists(self, path: str) -> bool:
        return path in self.objects

    def download_text(self, path: str) -> str:
        stored = self.objects[path]
        return stored if isinstance(stored, str) else stored.decode("utf-8")

    def upload(self, path: str, content: bytes, content_type: str) -> None:
        self.objects[path] = content
