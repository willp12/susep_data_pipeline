"""What earlier editions said: the memory of the agents.

Everything here but ``read_report`` comes from the titles and questions in
``manifest.json``, one small GET. The prompt always carries the latest editions
in full (``build_history_digest``), a map of what every edition covered
(``coverage_map``) and all that was said on the lines in alert
(``earlier_on``). The agent looks up the rest with ``search_reports`` and
``read_report``, which are tools.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from src.agent.publisher import ReportStore
from src.agent.topics import LINES, SUBJECTS, groups_in, topics_in
from src.story.text import plain

# Matches YYYY-MM-DD and same-day reruns YYYY-MM-DD_2, _3, …
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:_\d+)?$")

_NO_HISTORY = "(Nenhum report anterior — este é o primeiro. Faça um baseline amplo do mercado.)"

_MOST_FOUND = 60  # titles a search answers with
_MOST_ON_ALERT = 12  # titles on each line in alert


def next_mode(manifest: Mapping[str, Any]) -> str:
    """Mode of a short edition, alternating 1:1: 'deep-dive' | 'novo ângulo'.

    The model, left to choose, picked "novo ângulo" in 12/12 observed runs and
    never exercised read_report — so the pipeline assigns the mode instead.
    The last published edition's mode flips the next one. A full deck
    ("panorama") counts as non-deep-dive, so the short edition that follows
    deepens something from it.
    """
    entries = _latest_first(manifest)
    if not entries:
        return "novo ângulo"
    return "novo ângulo" if entries[0].get("mode") == "deep-dive" else "deep-dive"


def _latest_first(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    return sorted(manifest.get("reports", []), key=lambda e: str(e["stem"]), reverse=True)


def build_history_digest(manifest: Mapping[str, Any], max_reports: int = 10) -> str:
    """The latest editions, about two months of them: titles and questions left open."""
    blocks: list[str] = []
    for entry in _latest_first(manifest)[:max_reports]:
        titles = entry.get("titles") or []
        if not titles:
            continue
        edition = f" ({entry['edition']})" if entry.get("edition") else ""
        lines = [f"### {entry['stem']}{edition}"]
        lines.extend(f"- {title}" for title in titles)
        lines.extend(f"- Em aberto: {question}" for question in entry.get("questions") or [])
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks) if blocks else _NO_HISTORY


def _titles(manifest: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every title ever published, with its edition, the latest first."""
    return [
        (str(entry["stem"]), title)
        for entry in _latest_first(manifest)
        for title in entry.get("titles") or ()
    ]


def coverage_map(manifest: Mapping[str, Any]) -> str:
    """Every line and subject, the one left alone for longest first, then the groups."""
    topics: dict[str, list[tuple[str, str]]] = {topic: [] for topic in LINES | SUBJECTS}
    groups: dict[str, list[str]] = defaultdict(list)
    for stem, title in _titles(manifest):
        for topic in topics_in(title):
            topics[topic].append((stem, title))
        for group in groups_in(title):
            groups[group].append(stem)
    rows = []
    for topic, found in sorted(topics.items(), key=lambda item: item[1][:1]):
        if not found:
            rows.append(f"- {topic}: nunca")
            continue
        editions, (latest, title) = len({stem for stem, _ in found}), found[0]
        rows.append(f"- {topic}: edições {editions}, a última {latest}, “{title}”")
    named = sorted(((len(set(stems)), stems[0], group) for group, stems in groups.items()))
    ranking = "; ".join(f"{group} {count} ({latest})" for count, latest, group in named[::-1])
    return "\n".join([*rows, "", f"Grupos, em quantas edições e a última: {ranking or 'nenhum'}"])


def titles_about(manifest: Mapping[str, Any], subject: str) -> list[str]:
    """Every title on a line, a group or a word, the latest first."""
    topics = topics_in(subject) | groups_in(subject)
    word = plain(subject)
    return [
        f"{stem}: {title}"
        for stem, title in _titles(manifest)
        if (topics <= topics_in(title) | groups_in(title) if topics else word in plain(title))
    ]


def earlier_on(manifest: Mapping[str, Any], lines: Iterable[str]) -> str:
    """What was already said on each of these lines."""
    blocks = []
    for line in dict.fromkeys(lines):
        titles = titles_about(manifest, line)
        shown = [f"- {title}" for title in titles[:_MOST_ON_ALERT]]
        if left := len(titles) - len(shown):
            shown.append(f"- (mais {left}, em `search_reports`)")
        blocks.append("\n".join([f"**{line}**", *(shown or ["- nada ainda"])]))
    return "\n\n".join(blocks)


def search_reports(subject: str, *, store: ReportStore | None = None) -> str:
    """The answer of the tool: titles on a subject, or that there are none."""
    titles = titles_about((store or ReportStore()).load_manifest(), subject)
    if not titles:
        return f"no title mentions {subject}"
    listing = "\n".join(titles[:_MOST_FOUND])
    return f"{len(titles)} found, the latest first\n{listing}"


def read_report(report_date: str, *, store: ReportStore | None = None) -> str:
    """Return the full markdown of a previous report by stem (YYYY-MM-DD[_n]).

    Reports newer than the analysis/SQL split keep their queries in a separate
    appendix; when the manifest points to one it's appended, so a deep-dive
    still sees the SQL behind the numbers. Backfilled (older) reports carry
    the SQL inline and have no appendix.
    """
    if not _DATE_RE.match(report_date):
        raise ValueError(f"report_date must be YYYY-MM-DD, got {report_date!r}")
    target_store = store or ReportStore()

    manifest = target_store.load_manifest()
    entry = next(
        (e for e in manifest.get("reports", []) if e["stem"] == report_date),
        None,
    )
    if entry is None:
        raise FileNotFoundError(f"No report found for {report_date}")

    text = target_store.download_text(entry["report_path"])
    if entry.get("queries_path"):
        text = f"{text}\n\n---\n\n{target_store.download_text(entry['queries_path'])}"
    return text
