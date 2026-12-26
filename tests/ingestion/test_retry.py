"""SUSEP's site fails often: the page is down, or the download stops halfway."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

import src.ingestion.downloader as dl
import src.ingestion.retry as retry
import src.ingestion.scraper as scraper

_URL = "https://susep.example/x"


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    slept: list[int] = []
    monkeypatch.setattr(retry.time, "sleep", slept.append)
    return slept


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: int | Exception) -> None:
    left = iter(answers)

    def get(url: str, **_: object) -> httpx.Response:
        answer = next(left)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, text="página", request=httpx.Request("GET", url))

    monkeypatch.setattr(scraper.httpx, "get", get)


def test_the_page_is_asked_again_until_it_answers(
    monkeypatch: pytest.MonkeyPatch, waits: list[int]
) -> None:
    _answers(monkeypatch, httpx.ConnectTimeout("timed out"), 500, 200)
    assert scraper.fetch_page(_URL) == "página"
    assert waits == [60, 120]


def test_a_site_that_stays_down_says_so_after_a_quarter_of_an_hour(
    monkeypatch: pytest.MonkeyPatch, waits: list[int]
) -> None:
    _answers(monkeypatch, *[500] * 5)
    with pytest.raises(RuntimeError, match="SUSEP's page failed 5 times") as failure:
        scraper.fetch_page(_URL)
    # One line, with what the site said: it goes into the e-mail.
    assert "500 Internal Server Error" in str(failure.value)
    assert "\n" not in str(failure.value)
    assert sum(waits) == 15 * 60


def test_only_the_faults_of_the_site_are_worth_another_try(waits: list[int]) -> None:
    def bug() -> None:
        raise KeyError("ours")

    with pytest.raises(KeyError):
        retry.insist("x", bug, (1, 2))
    assert waits == []


def _zip() -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("Ses_seguros.csv", "damesano;coenti\n" * 500)
    return content.getvalue()


def _bodies(monkeypatch: pytest.MonkeyPatch, *bodies: bytes | Exception) -> None:
    """What each try of the download brings; an exception comes after half of the zip."""
    left = iter(bodies)

    def chunks(body: bytes | Exception) -> Iterator[bytes]:
        if isinstance(body, Exception):
            yield _zip()[:200]
            raise body
        yield body

    @contextmanager
    def stream(method: str, url: str, **_: object) -> Iterator[httpx.Response]:
        yield httpx.Response(200, content=chunks(next(left)), request=httpx.Request(method, url))

    monkeypatch.setattr(dl.httpx, "stream", stream)


@pytest.mark.parametrize(
    "first",
    [
        httpx.RemoteProtocolError("peer closed connection"),
        b"<html>Runtime Error</html>",
        _zip()[:-30],  # cut, and the server didn't notice
    ],
    ids=["dropped", "error page", "cut"],
)
def test_a_download_that_breaks_starts_over(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, waits: list[int], first: bytes | Exception
) -> None:
    _bodies(monkeypatch, first, _zip())
    dest = tmp_path / "base.zip"
    assert dl.stream_download_to_file(_URL, dest) == len(_zip())
    assert dest.read_bytes() == _zip()  # nothing is left of the first try
    assert waits == [60]


def test_a_download_that_never_ends_well_stops_the_ingestion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, waits: list[int]
) -> None:
    _bodies(monkeypatch, *[b"<html>Runtime Error</html>"] * 3)
    with pytest.raises(RuntimeError, match=r"failed 3 times.*aren't a whole zip"):
        dl.stream_download_to_file(_URL, tmp_path / "base.zip")
    assert waits == [60, 300]
