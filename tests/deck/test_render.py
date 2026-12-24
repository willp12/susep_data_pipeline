"""Runs only where LibreOffice is installed: in CI, in the image, and on most desktops."""

from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from src.deck import render
from src.deck.builder import build_deck
from src.deck.render import RenderError, find_soffice, to_images, to_pdf
from tests.deck._sample import sample_deck


def _has_libreoffice() -> bool:
    try:
        find_soffice()
    except RenderError:
        return False
    return True


needs_libreoffice = pytest.mark.skipif(not _has_libreoffice(), reason="LibreOffice isn't installed")


def _fonts(pdf: Path) -> set[str]:
    names = re.findall(rb"/FontName\s*/[A-Z]{6}\+([A-Za-z]+)", pdf.read_bytes())
    return {name.decode() for name in names}


@needs_libreoffice
def test_the_deck_becomes_a_pdf_with_the_right_fonts(tmp_path: Path) -> None:
    spec = sample_deck()
    source = tmp_path / "deck.pptx"
    build_deck(spec, source)
    pdf = to_pdf(source)

    document = pdfium.PdfDocument(pdf)
    texts = [page.get_textpage().get_text_range() for page in document]
    document.close()
    assert len(texts) == len(spec.slides)
    assert "49,1%" in texts[2]
    assert "50%" in texts[2]  # an axis tick, which LibreOffice formats itself

    fonts = _fonts(pdf)
    titles = fonts & {"Georgia", "Caladea"}
    body = fonts & {"Arial", "ArialMT", "LiberationSans"}
    assert titles and body, fonts
    assert fonts == titles | body  # anything else is a fallback with other widths

    images = to_images(pdf, tmp_path / "pages")
    assert len(images) == len(spec.slides)


@needs_libreoffice
def test_linux_prints_the_titles_in_caladea(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Desktops have Georgia, so this runs the Linux settings everywhere."""
    monkeypatch.setattr(render.sys, "platform", "linux")
    source = tmp_path / "deck.pptx"
    build_deck(sample_deck(), source)
    fonts = _fonts(to_pdf(source))
    assert "Caladea" in fonts and "Georgia" not in fonts, fonts


def test_a_missing_libreoffice_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOFFICE_PATH", raising=False)
    monkeypatch.setattr(render, "_WINDOWS_SOFFICE", Path("nowhere"))
    monkeypatch.setattr(render.shutil, "which", lambda _: None)
    with pytest.raises(RenderError, match="LibreOffice"):
        find_soffice()
