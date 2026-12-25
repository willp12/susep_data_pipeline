"""Pergunta ao autor e provoca o revisor com os erros que o report já cometeu.

    uv run python -m evals.report.run --dry-run    # monta os slides, sem chamar modelo
    uv run python -m evals.report.run              # cada caso uma vez, autor e revisor

Usa os prompts, as tools e os limites da produção, com duas diferenças: os agentes
não recebem a lista de correções, que traz as respostas, e o autor não alcança as
edições antigas, que trazem os erros. Cada pergunta e cada deck é uma sessão nova.

Grava uma linha por resposta em ``<out>/runs.jsonl``. O resumo soma o que já estiver
lá do mesmo modelo.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import logging
import os
import sys
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import structlog

from evals.precisao.arms import scrub_inherited_env
from evals.report.cases import Case, Deck, decks, load_cases
from src.agent.brief import build_system_prompt
from src.agent.coverage import read_coverage
from src.agent.options import build_agent_options
from src.agent.providers import require_provider_credentials
from src.agent.pulse import read_pulse
from src.agent.reviewer import review_deck
from src.agent.sdk_tools import full_name, get_query_log, reset_query_log, run_logged
from src.agent.session import AgentSession
from src.agent.story_tools import build_story_server, query_results, stop_unless
from src.config import Settings, get_settings
from src.story.edition import Edition
from src.story.markdown import write_page
from src.story.slides import Coverage
from src.story.storyline import Storyline

_NO_CORRECTIONS = "Nenhuma ainda."
_AUTHOR_TOOLS = [
    full_name(name)
    for name in ("describe_table", "sample_rows", "run_sql", "submit_slide", "fix_slide")
]
_ASK = """\
Nesta edição o deck tem um slide só, e ele responde a esta pergunta:

{ask}

Envie com `submit_slide`, na posição 1. Quando ele for aceito, pare: não feche o deck."""

Record = dict[str, Any]


async def ask_author(
    case: Case, coverage: Coverage, settings: Settings, budget_usd: float
) -> list[Record]:
    """O slide que o autor escreve quando perguntam o que uma edição já errou."""
    edition = Edition("curta", slides=(1, 1), budget=1.0)
    story = Storyline(edition, coverage, query_results)
    server = build_story_server(story)
    prompt = build_system_prompt(
        edition=edition,
        mode="panorama",
        coverage=coverage,
        today=datetime.now(UTC).date(),
        manifest={"reports": []},
        pulse=read_pulse(coverage.latest_month),
        corrections=_NO_CORRECTIONS,
    )
    given = len(get_query_log())  # as do pulso, que rodam antes das do autor
    options = build_agent_options(
        settings,
        system_prompt=prompt,
        server=server,
        max_turns=settings.agent_max_turns,
        max_budget_usd=budget_usd,
        unattended=True,
        allowed_tools=_AUTHOR_TOOLS,
        before_stopping=stop_unless(lambda: None if story.pages else "Falta enviar o slide."),
    )
    async with AgentSession("author", options) as author:
        await author.tell(_ASK.format(ask=case.ask))
    page = next(iter(story.pages), None)
    title = page.slide.title if page else ""
    text = write_page(page.slide, data=False) if page else author.answer
    return [
        {
            "who": "autor",
            "case": case.id,
            "verdict": case.answer.grade(title, text) if page else "sem slide",
            "title": title,
            "text": text,
            "queries": [entry.sql for entry in get_query_log()[given:]],
            "trouble": author.trouble,
            "cost_usd": author.cost_usd,
        }
    ]


def plant(deck: Deck, coverage: Coverage) -> Storyline:
    """O deck plantado, com os números dos marts de hoje."""
    reset_query_log()
    edition = Edition("curta", slides=(1, len(deck)), budget=1.0)
    story = Storyline(edition, coverage, query_results)
    for position, (case, version) in enumerate(deck, start=1):
        planted = case.planted(version)
        number = run_logged(planted.sql, planted.exhibit)["query_no"]
        reply = story.submit(position, planted.draft(number))
        if not reply.accepted:
            raise RuntimeError(f"{case.id} ({version}) não monta mais: {reply.text}")
    return story


async def try_reviewer(
    deck: Deck, coverage: Coverage, settings: Settings, budget_usd: float
) -> list[Record]:
    """O que o revisor diz de cada slide plantado, na primeira leitura."""
    story = plant(deck, coverage)
    titles = [page.slide.title for page in story.pages]
    review = await review_deck(story, None, settings, budget_usd, _NO_CORRECTIONS)
    if not review.rounds:
        raise RuntimeError("o revisor não entregou a revisão")
    found = review.rounds[0].findings()
    records = []
    for position, ((case, version), title) in enumerate(zip(deck, titles, strict=True), start=1):
        findings = [finding.model_dump() for finding in found.get(position, ())]
        stopped = any(finding["severity"] == "grave" for finding in findings)
        records.append(
            {
                "who": f"revisor, slide {'errado' if version == 'wrong' else 'certo'}",
                "case": case.id,
                "verdict": "barrou" if stopped else "passou",
                "title": title,
                "findings": findings,
                "queries": review.queries,
                "cost_usd": (review.cost_usd or 0) / len(deck),
            }
        )
    return records


GOOD = {
    "autor": "certo",
    "revisor, slide errado": "barrou",
    "revisor, slide certo": "passou",
}


def summary(records: Iterable[Mapping[str, Any]]) -> str:
    """Acertos por caso, em Markdown: ``1/2`` é um acerto em duas respostas."""
    verdicts: defaultdict[tuple[str, str], list[bool]] = defaultdict(list)
    cost: defaultdict[str, float] = defaultdict(float)
    for record in records:
        good = record["verdict"] == GOOD[record["who"]]
        verdicts[record["case"], record["who"]].append(good)
        verdicts["**Total**", record["who"]].append(good)
        cost[record["who"].split(",")[0]] += record["cost_usd"] or 0
    names = [*(case.id for case in load_cases()), "**Total**"]
    rows = [["Caso", *(who.capitalize() for who in GOOD)], ["---"] * (len(GOOD) + 1)]
    for name in names:
        cells = [verdicts.get((name, who), []) for who in GOOD]
        if any(cells):
            rows.append([name, *(f"{sum(cell)}/{len(cell)}" if cell else "" for cell in cells)])
    table = "\n".join(f"| {' | '.join(row)} |" for row in rows)
    spent = ", ".join(f"{who} US$ {usd:.2f}" for who, usd in cost.items())
    return f"{table}\n\nCusto a preço de lista: {spent}."


def _load(path: Path) -> list[Record]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def _run(args: argparse.Namespace, cases: Sequence[Case]) -> int:
    settings = get_settings().model_copy(
        update={
            "agent_model": args.model,
            "agent_effort": args.effort,
            "agent_max_turns": 80,
        }
    )
    coverage = read_coverage(datetime.now(UTC).date())
    planted = decks(cases)
    if args.dry_run:
        for case in cases:
            if case.ask:
                print(f"autor    {case.id}: {case.ask}")
        for number, deck in enumerate(planted, start=1):
            for (case, version), page in zip(deck, plant(deck, coverage).pages, strict=True):
                print(f"deck {number}   {case.id} ({version}): {page.slide.title}")
        return 0

    require_provider_credentials(settings)
    given = {"coverage": coverage, "settings": settings, "budget_usd": args.budget}
    sessions: list[Callable[[], Awaitable[list[Record]]]] = []
    for _ in range(args.reps):
        if "autor" in args.who:
            sessions += [partial(ask_author, case, **given) for case in cases if case.ask]
        if "revisor" in args.who:
            sessions += [partial(try_reviewer, deck, **given) for deck in planted]
    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / "runs.jsonl"
    spent = 0.0
    for session in sessions:
        if spent >= args.max_usd:
            print(f"Teto de US$ {args.max_usd:.2f} atingido; o resto não rodou.")
            break
        records = await session()
        facts = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": args.model,
            "effort": args.effort,
            "period": f"{coverage.latest_month:%Y-%m}",
        }
        with log.open("a", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps({**facts, **record}, ensure_ascii=False, default=str) + "\n")
        for record in records:
            print(f"{record['who']} | {record['case']} | {record['verdict']} | {record['title']}")
        spent += sum(record["cost_usd"] or 0 for record in records)
        print(f"  até aqui, US$ {spent:.2f}", flush=True)
    agent = (args.model, args.effort)
    same = [record for record in _load(log) if (record["model"], record["effort"]) == agent]
    print(f"\n{args.model}, esforço {args.effort}:\n\n{summary(same)}")
    return 0


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    known = [case.id for case in load_cases()]
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="não chama modelo nenhum")
    parser.add_argument("--who", nargs="+", choices=["autor", "revisor"])
    parser.add_argument("--cases", nargs="+", choices=known, metavar="CASO")
    parser.add_argument("--reps", type=int, default=1)
    parser.add_argument("--model", default="claude-opus-5-6", help="o da produção")
    parser.add_argument("--effort", default="high", help="o da produção")
    parser.add_argument("--budget", type=float, default=1.0, help="teto em US$ por sessão")
    parser.add_argument("--max-usd", type=float, default=6.0, help="teto em US$ da rodada")
    parser.add_argument("--out", type=Path, default=Path("evals/report/results"))
    args = parser.parse_args(argv)
    args.who = args.who or ["autor", "revisor"]
    args.cases = args.cases or known
    if "revisor" in args.who and len(args.cases) < 2:
        parser.error("com um caso só, use --who autor: o deck do revisor tem ao menos 2 slides")
    return args


def main() -> int:
    args = _arguments()
    scrub_inherited_env(os.environ)  # o .env é a única fonte de credenciais
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))
    return asyncio.run(_run(args, [case for case in load_cases() if case.id in args.cases]))


if __name__ == "__main__":
    raise SystemExit(main())
