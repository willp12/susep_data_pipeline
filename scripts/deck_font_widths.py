"""Regenerate src/deck/font_widths.json, the character widths the slide engine measures with.

The engine has to know whether a title fits in two lines before anything is
rendered, on machines that don't have the fonts (CI, the Airflow image). Widths
are all it needs, so we store those instead of shipping font files.

Only needed when a font or the character set changes. fontTools isn't a project
dependency, so run it on its own, on a machine with the fonts:

    uv run --no-project --with fonttools python scripts/deck_font_widths.py C:/Windows/Fonts
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parents[1] / "src" / "deck" / "font_widths.json"
FACES = {
    "georgia": "georgia.ttf",
    "arial": "arial.ttf",
    "arial-bold": "arialbd.ttf",
}
# Latin letters, digits and the punctuation a Portuguese report uses.
CHARS = [
    *map(chr, range(0x20, 0x7F)),
    *map(chr, range(0xA0, 0x180)),
    # dashes, curly quotes, bullet, ellipsis, minus, approx., <=, >=, arrow, euro
    *"\u2013\u2014\u2018\u2019\u201c\u201d\u2022\u2026\u2212\u2248\u2264\u2265\u2192\u20ac",
]


def main(fonts_dir: Path) -> None:
    tables: dict[str, dict[str, float]] = {}
    for face, filename in FACES.items():
        font = TTFont(fonts_dir / filename)
        em, cmap, advance = font["head"].unitsPerEm, font.getBestCmap(), font["hmtx"]
        tables[face] = {
            char: round(advance[cmap[ord(char)]][0] / em, 4) for char in CHARS if ord(char) in cmap
        }
    text = json.dumps(tables, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    OUT.write_text(text + "\n", encoding="utf-8")
    print(f"{OUT}: {', '.join(f'{k} {len(v)}' for k, v in tables.items())}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
