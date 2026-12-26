"""Fills ``{q3[Automóvel].premio:bi1}`` in a sentence, and refuses typed numbers."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from src.story.direction import check_verbs
from src.story.formats import write_value
from src.story.results import REFERENCE, Reader, StoryError

_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
# A threshold in the units of the data, to be printed like the data: {=0.5:pct0}.
_CONSTANT = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*:\s*((?:\+|abs )?[a-z]+\d?)")

# Digits that aren't data: addresses, dates, windows, codes of a ramo, laws and names.
_NOT_DATA = re.compile(
    r"\b(?:https?://|[\w-]+(?:\.[\w-]+)*\.(?:br|com|org|net)\b)\S*"
    r"|\b\d{1,2}/\d{1,2}/\d{4}\b|\b(?:0[1-9]|[12]\d|3[01])/(?:0[1-9]|1[0-2])\b"
    r"|\b[1-4]T\d{2}\b"
    r"|\b[1-4]º (?:tri|sem)\w*"
    r"|\b(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)/\d{2,4}\b"
    r"|\b\d{1,2} de (?:janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro"
    r"|outubro|novembro|dezembro)\b"
    r"|\b(?:19|20)\d{2}\b"
    r"|\b\d{1,2} (?:meses|trimestres|semestres|anos|semanas|dias)\b"
    r"|\bramos? \d{4}(?:(?:,| e| ou| ao| para o) \d{4})*\b|\(\d{4}\)"
    r"|\b(?:Lei|Resolução|Circular|Decreto|IFRS|CPC)[^\d,;]{0,20}[\d./-]+"
    r"|\b[^\W\d]+\d+\b",  # XS2, G4S
    re.IGNORECASE,
)
# Quotes and dashes to a single kind, and no markdown marks.
_SIGNS = str.maketrans("\u201c\u201d\u2018\u2019–—−", "\"\"''---", "*_`#")
_TYPED = re.compile(r"(?:R\$ ?)?[+\-−]?\d[\d.,]*(?:\s?(?:%|x\b|mi\b|bi\b|mil\b|pontos?\b|p\.p\.))?")


def fill(text: str, reader: Reader, where: str) -> str:
    """Return the sentence with its numbers. What's wrong goes to ``reader.problems``."""
    for typed in _typed_numbers(text):
        reader.problems.append(
            f'{where}: "{typed}" was typed by hand. Point to a query, as in '
            f"{{q3.column:pct1}}, or write {{={typed}}} if it isn't a figure from the data"
        )

    check_verbs(text, reader, where)

    def replace(match: re.Match[str]) -> str:
        try:
            return _resolve(match[1].strip(), reader)
        except StoryError as error:
            reader.problems.append(f"{where}: {error}")
            return "?"

    return _PLACEHOLDER.sub(replace, text)


def listed(names: Sequence[str]) -> str:
    """As a sentence lists them: "a, b e c"."""
    return " e ".join(filter(None, [", ".join(names[:-1]), *names[-1:]]))


def plain(text: str) -> str:
    """The words alone, to compare texts: no accents, capitals, markdown or line breaks."""
    letters = unicodedata.normalize("NFKD", text.translate(_SIGNS))
    bare = "".join(char for char in letters if not unicodedata.combining(char))
    return " ".join(bare.casefold().split())


def _typed_numbers(text: str) -> list[str]:
    bare = _NOT_DATA.sub(" ", _PLACEHOLDER.sub(" ", text))
    return [match[0].strip().rstrip(".,") for match in _TYPED.finditer(bare)]


def _resolve(content: str, reader: Reader) -> str:
    if content.startswith("="):
        typed = content[1:].strip()
        constant = _CONSTANT.fullmatch(typed)
        return write_value(float(constant[1]), constant[2], content) if constant else typed
    match = REFERENCE.match(content)
    if not match:
        raise StoryError(f"{{{content}}} is not a reference; write {{q3.column:pct1}}")
    code = content[match.end() :].strip()
    if code and not code.startswith(":"):
        raise StoryError(f"{{{content}}} has something after the column; write {{q3.column:pct1}}")
    return write_value(reader.value(match[0]), code[1:].strip() or None, match[0])
