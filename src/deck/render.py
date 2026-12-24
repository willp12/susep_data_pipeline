"""Turns the .pptx into a PDF with LibreOffice, and the PDF into page images."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pypdfium2 as pdfium

_WINDOWS_SOFFICE = Path(r"C:\Program Files\LibreOffice\program\soffice.com")

# A throwaway profile per run, for two reasons: two conversions never fight over
# the same lock, and these settings don't depend on the machine. The locale gives
# the axis its decimal comma.
_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry"
 xmlns:xs="http://www.w3.org/2001/XMLSchema"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Setup/L10N">
 <prop oor:name="ooSetupSystemLocale" oor:op="fuse"><value>pt-BR</value></prop></item>
{fonts}</oor:items>
"""

# Linux has no Georgia. Caladea is a free serif a little narrower, so whatever the
# engine measured still fits. "Always" is what makes the pair count: without it
# LibreOffice skips the entry and takes the font that fontconfig suggests. Arial
# needs no pair, because every system maps it to Liberation Sans, of equal widths.
_LINUX_FONTS = """<item oor:path="/org.openoffice.Office.Common/Font/Substitution">
 <prop oor:name="Replacement" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Font/Substitution/FontPairs">
 <node oor:name="_0" oor:op="replace">
  <prop oor:name="Always" oor:op="fuse"><value>true</value></prop>
  <prop oor:name="OnScreenOnly" oor:op="fuse"><value>false</value></prop>
  <prop oor:name="ReplaceFont" oor:op="fuse"><value>Georgia</value></prop>
  <prop oor:name="SubstituteFont" oor:op="fuse"><value>Caladea</value></prop>
 </node></item>
"""


class RenderError(RuntimeError):
    """LibreOffice is missing, or didn't produce the PDF."""


def find_soffice() -> str:
    for candidate in (
        os.environ.get("SOFFICE_PATH"),
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        str(_WINDOWS_SOFFICE) if _WINDOWS_SOFFICE.exists() else None,
    ):
        if candidate:
            return candidate
    raise RenderError("LibreOffice not found; install it or set SOFFICE_PATH")


def to_pdf(pptx: Path, *, timeout: float = 180) -> Path:
    """Convert next to the .pptx and return the path of the PDF."""
    pdf = pptx.with_suffix(".pdf")
    pdf.unlink(missing_ok=True)
    soffice = find_soffice()
    with tempfile.TemporaryDirectory(prefix="deck-", ignore_cleanup_errors=True) as profile:
        settings = Path(profile, "user", "registrymodifications.xcu")
        settings.parent.mkdir()
        fonts = _LINUX_FONTS if sys.platform == "linux" else ""
        settings.write_text(_SETTINGS.format(fonts=fonts), encoding="utf-8")
        command = [
            soffice,
            f"-env:UserInstallation={Path(profile).resolve().as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(pptx.parent.resolve()),
            str(pptx.resolve()),
        ]
        try:
            # Fixed arguments and our own file: nothing here comes from outside.
            done = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as error:
            raise RenderError(f"LibreOffice took more than {timeout:.0f}s") from error
    if not pdf.exists():
        detail = (done.stderr or done.stdout).strip()[-500:]
        raise RenderError(f"LibreOffice wrote no PDF (exit {done.returncode}): {detail}")
    return pdf


def to_images(pdf: Path, out_dir: Path, *, width: int = 1280) -> list[Path]:
    """Save each page as a PNG ``width`` pixels wide."""
    out_dir.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(pdf)
    try:
        paths = []
        for index, page in enumerate(document, start=1):
            image = page.render(scale=width / page.get_width()).to_pil()
            paths.append(out_dir / f"slide-{index:02d}.png")
            image.save(paths[-1])
        return paths
    finally:
        document.close()
