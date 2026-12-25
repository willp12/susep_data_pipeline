import base64
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

import src.agent.emailer as emailer
from src.config import Settings
from src.story.mail import Mail

_MAIL = Mail(subject="SUSEP out/26: Danos subiu", html="<p>Danos</p>", text="Danos")


def _payload(files: list[Path], to: str = "will@example.com") -> dict[str, Any]:
    return emailer.build_payload(_MAIL, files, sender="bot@example.com", to=to)


def test_build_payload_has_parts_and_attachments(tmp_path: Path) -> None:
    pdf, sql = tmp_path / "2026-06-09.pdf", tmp_path / "2026-06-09.sql.md"
    pdf.write_bytes(b"%PDF")
    sql.write_text("SELECT 1", encoding="utf-8")
    payload = _payload([pdf, sql])
    assert payload["subject"] == "SUSEP out/26: Danos subiu"
    assert payload["sender"] == {"email": "bot@example.com", "name": "SUSEP Insights"}
    assert payload["to"] == [{"email": "will@example.com"}]
    assert (payload["htmlContent"], payload["textContent"]) == ("<p>Danos</p>", "Danos")
    # .txt suffix: Brevo rejects .md attachments ("Unsupported file format").
    names = [att["name"] for att in payload["attachment"]]
    assert names == ["2026-06-09.pdf", "2026-06-09.sql.md.txt"]
    assert base64.b64decode(payload["attachment"][0]["content"]) == b"%PDF"


def test_build_payload_without_files_has_no_attachment_key() -> None:
    assert "attachment" not in _payload([])


def test_recipients_supports_comma_separated_list() -> None:
    payload = _payload([], to="a@x.com, b@y.com")
    assert payload["to"] == [{"email": "a@x.com"}, {"email": "b@y.com"}]


def test_the_ingestion_runs_without_the_libraries_of_the_agent() -> None:
    # They are in a dependency group that the ingestion worker doesn't install.
    absent = ("claude_agent_sdk", "pptx", "PIL", "pypdfium2")
    code = f"import sys; sys.modules.update(dict.fromkeys({absent})); import src.main"
    subprocess.run([sys.executable, "-c", code], check=True)


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "brevo_api_key": "key",
        "report_email_to": "will@example.com",
        "report_email_from": "bot@example.com",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


class _FakePost:
    """Captures the httpx.post call and returns a canned response."""

    def __init__(self, response: httpx.Response | None = None) -> None:
        self.response = response or httpx.Response(201, json={"messageId": "1"})
        self.url: str | None = None
        self.json: dict[str, Any] | None = None
        self.headers: dict[str, str] | None = None

    def __call__(
        self,
        url: str,
        *,
        json: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        self.url = url
        self.json = json
        self.headers = headers
        return self.response


def test_send_report_skips_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings(brevo_api_key=""))
    status = emailer.send_report(_MAIL, [])
    assert status == "skipped"


def test_send_report_skips_without_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings(report_email_from=""))
    status = emailer.send_report(_MAIL, [])
    assert status == "skipped"


def test_send_report_posts_to_brevo(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakePost()
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings())
    monkeypatch.setattr(emailer.httpx, "post", fake)

    status = emailer.send_report(_MAIL, [])
    assert status == "sent"
    assert fake.url == emailer._BREVO_URL
    assert fake.headers is not None and fake.headers["api-key"] == "key"
    assert fake.json is not None
    assert fake.json["sender"]["email"] == "bot@example.com"
    assert fake.json["to"] == [{"email": "will@example.com"}]
    assert fake.json["subject"] == _MAIL.subject


def test_send_ingest_notification_builds_and_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakePost()
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings())
    monkeypatch.setattr(emailer.httpx, "post", fake)

    status = emailer.send_ingest_notification(period="202603")
    assert status == "sent"
    assert fake.json is not None
    assert "202603" in fake.json["subject"]
    assert fake.json["to"] == [{"email": "will@example.com"}]
    assert "202603" in fake.json["textContent"]
    assert "attachment" not in fake.json


def test_send_ingest_notification_skips_when_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings(report_email_to=""))
    assert emailer.send_ingest_notification(period="202603") == "skipped"


def test_send_report_failure_is_contained(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(emailer, "get_settings", lambda: _settings())
    monkeypatch.setattr(emailer.httpx, "post", boom)

    status = emailer.send_report(_MAIL, [])
    assert status == "failed"


def test_send_report_non_2xx_is_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakePost(response=httpx.Response(401, text='{"code":"unauthorized"}'))
    monkeypatch.setattr(emailer, "get_settings", lambda: _settings())
    monkeypatch.setattr(emailer.httpx, "post", fake)

    status = emailer.send_report(_MAIL, [])
    assert status == "failed"
