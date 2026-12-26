"""Tests the verbs: what follows "subiu" has to be a rise.

A right number under the wrong verb is easy to write and hard to spot, and the
sign is in the data. So "caiu {q3.var:abs pct1}" only passes if the change is
negative, and "subiu de {a} para {b}" only if b is larger than a.
"""

from __future__ import annotations

import re

from src.story.results import REFERENCE, Reader, StoryError

_UP_VERBS = (
    r"subi(?:u|ram)|cresce(?:u|ram)|avanç(?:ou|aram)|aument(?:ou|aram)|ganh(?:ou|aram)"
    r"|salt(?:ou|aram)|dispar(?:ou|aram)|aceler(?:ou|aram)"
)
_DOWN_VERBS = (
    r"ca(?:iu|íram)|recu(?:ou|aram)|encolhe(?:u|ram)|diminu(?:iu|íram)|perde(?:u|ram)"
    r"|cede(?:u|ram)|despenc(?:ou|aram)|reduzi(?:u|ram)|desaceler(?:ou|aram)"
)
_UP_NOUNS = r"altas?|aumento|crescimento|avanço|salto|ganho|elevação"
_DOWN_NOUNS = r"quedas?|recuo|redução|baixa|perda|retração|encolhimento|diminuição"
_HEDGE = r"(?:(?:só|apenas|quase|cerca de|mais de|menos de|outr[oa]s|bem|até|já)\s+)*"
_CELL = r"\{([^{}=][^{}]*)\}"


def _lead(verbs: str, nouns: str) -> str:
    return rf"\b(?P<word>(?:{verbs})\s+|(?:{nouns})\s+de\s+){_HEDGE}"


def _change(verbs: str, nouns: str) -> re.Pattern[str]:
    return re.compile(rf"{_lead(verbs, nouns)}{_CELL}(?!\s+(?:para|a)\b)", re.IGNORECASE)


def _levels(verbs: str) -> re.Pattern[str]:
    lead = rf"\b(?P<word>(?:{verbs})\s+)de\s+"
    between = r"[^{}.;]{0,30}?\s+para\s+"
    return re.compile(rf"{lead}{_HEDGE}{_CELL}{between}{_HEDGE}{_CELL}", re.IGNORECASE)


_CHANGES = ((_change(_UP_VERBS, _UP_NOUNS), 1), (_change(_DOWN_VERBS, _DOWN_NOUNS), -1))
_LEVELS = ((_levels(_UP_VERBS), 1), (_levels(_DOWN_VERBS), -1))
_ENDINGS = (
    (re.compile(rf"{_lead(_UP_VERBS, _UP_NOUNS)}$", re.IGNORECASE), 1),
    (re.compile(rf"{_lead(_DOWN_VERBS, _DOWN_NOUNS)}$", re.IGNORECASE), -1),
)


def said_direction(before: str) -> int:
    """What the words right before a number say of it: 1 for a rise, -1 for a fall, else 0."""
    return next((sign for pattern, sign in _ENDINGS if pattern.search(before)), 0)


def check_verbs(text: str, reader: Reader, where: str) -> None:
    """Add to the problems every verb the data contradicts."""
    for pattern, sign in _LEVELS:
        for match in pattern.finditer(text):
            before, after = _number(match[2], reader), _number(match[3], reader)
            if before is not None and after is not None and (after - before) * sign <= 0:
                reader.problems.append(
                    f'{where}: "{match["word"].strip()}" but the data goes from '
                    f"{before:g} to {after:g}"
                )
    for pattern, sign in _CHANGES:
        for match in pattern.finditer(text):
            _check_change(match, sign, reader, where)


def _check_change(match: re.Match[str], sign: int, reader: Reader, where: str) -> None:
    word, cell = match["word"].strip(), match[2]
    value = _number(cell, reader)
    if value is None:
        return
    name = cell.split(":")[0].strip()
    if value * sign <= 0:
        reader.problems.append(
            f'{where}: "{word}" but {name} is {value:g}. The verb is tested by the sign, so '
            "point to the change itself (new minus old, or new / old - 1)"
        )
    elif sign < 0 and "abs" not in cell:
        reader.problems.append(
            f'{where}: "{word}" already says it fell; print the size with abs, as in '
            f"{{{name}:abs pct1}}"
        )


def _number(cell: str, reader: Reader) -> float | None:
    """The figure behind a placeholder; None for a date, a text or a broken reference."""
    match = REFERENCE.match(cell.strip())
    if not match:
        return None
    try:
        return reader.figure(match[0])
    except StoryError:
        return None  # fill() reports it, with the reason
