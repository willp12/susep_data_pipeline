"""An edition as an e-mail: the executive summary, for readers who stop there.

It carries the figures and messages of page 2, which the code tested and the
reviewer read, and nothing new. Outlook draws mail with Word, so the layout is
one column of table rows with inline styles.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path

from src.deck.metrics import parse
from src.deck.spec import Deck, SummarySlide
from src.deck.theme import BODY_FONT, TITLE_FONT, Color, web
from src.story.results import month_name
from src.story.retractions import label
from src.story.storyline import Storyline
from src.story.text import listed

_ATTACHED = {
    ".pdf": "o deck em PDF ({pages} páginas)",
    ".pptx": "o PowerPoint editável",
    ".md": "o SQL de cada query",
}
_ABOUT = (
    "Textos escritos por IA a partir de dados públicos. A última página do deck diz como os "
    "números foram conferidos."
)

_MUTED, _ACCENT = web(Color.MUTED), web(Color.PRIMARY)
_STYLES = {
    "top": f"font-size:13px;line-height:18px;color:{_MUTED}",
    "title": f"padding-top:8px;font-family:{TITLE_FONT},serif;font-size:24px;line-height:31px;"
    f"color:{web(Color.TITLE)}",
    "number": "padding-top:26px;font-size:30px;line-height:36px;font-weight:bold",
    "heading": "padding-top:2px;font-size:16px;line-height:23px;font-weight:bold",
    "text": "padding-top:2px;font-size:15px;line-height:22px",
    "label": f"padding-top:30px;font-size:13px;line-height:18px;font-weight:bold;color:{_ACCENT}",
    "item": "padding-top:4px;font-size:14px;line-height:20px",
    "foot": f"padding-top:30px;font-size:12px;line-height:17px;color:{_MUTED}",
}


@dataclass(frozen=True)
class Mail:
    subject: str
    html: str
    text: str


@dataclass(frozen=True)
class _Line:
    kind: str  # one of _STYLES
    text: str
    color: Color | None = None


def write_mail(story: Storyline, deck: Deck, day: date, files: Iterable[Path]) -> Mail:
    """``files`` are the ones attached, named in the e-mail in the same order."""
    summary = next(slide for slide in deck.slides if isinstance(slide, SummarySlide))
    month = month_name(story.coverage.latest_month)
    edition = f"edição {story.edition.name} de {day:%d/%m/%Y}"
    attached = listed([_ATTACHED[file.suffix].format(pages=len(deck.slides)) for file in files])
    lines = [
        _Line("top", f"Insights SUSEP · {edition} · dados até {month}"),
        *([_Line("top", f"{story.coverage.caveat}.")] if story.coverage.caveat else []),
        _Line("title", summary.title),
    ]
    for block in summary.blocks:
        lines += [
            _Line("number", block.number, block.color),
            _Line("heading", block.heading),
            _Line("text", block.text),
        ]
    if story.asides:
        lines.append(_Line("label", "Também nesta edição"))
    for number, page in story.asides.items():
        corrects = f" ({label(page.corrects)})" if page.corrects else ""
        lines.append(_Line("item", f"Página {number}{corrects}: {page.slide.title}"))
    lines += [
        _Line("label", "Em anexo"),
        _Line("item", f"{attached[:1].upper()}{attached[1:]}."),
        _Line("foot", f"{summary.source}. {_ABOUT}"),
    ]
    return Mail(
        subject=_plain(f"SUSEP {month}: {summary.title}"),
        html=_page(map(_row, lines)),
        text=_as_text(lines),
    )


def _page(rows: Iterable[str]) -> str:
    # The width is an attribute for Outlook, which ignores max-width; phones obey it.
    return f"""\
<!doctype html>
<html lang="pt-BR">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head>
<body style="margin:0;padding:16px;background:#FFFFFF">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" \
style="max-width:100%;font-family:{BODY_FONT},sans-serif;color:{web(Color.INK)}">
{"\n".join(rows)}
</table>
</body>
</html>
"""


def _row(line: _Line) -> str:
    style = _STYLES[line.kind] + (f";color:{web(line.color)}" if line.color else "")
    # Everything a model wrote goes through escape, so it can't bring its own markup.
    parts = [(escape(run.text), run.bold) for run in parse(line.text)]
    content = "".join(f"<strong>{text}</strong>" if bold else text for text, bold in parts)
    return f'<tr><td style="{style}">{content}</td></tr>'


def _as_text(lines: Sequence[_Line]) -> str:
    """The same lines, with a blank one wherever the e-mail opens a gap."""
    gaps = {"title", "number", "label", "foot"}
    marks = {"item": "- "}
    return "\n".join(
        f"{'\n' if line.kind in gaps else ''}{marks.get(line.kind, '')}{_plain(line.text)}"
        for line in lines
    )


def _plain(text: str) -> str:
    """No bold marks and no unbreakable spaces."""
    return " ".join("".join(run.text for run in parse(text)).split())
