"""The merger tables are edited by hand, so these tests check the real files."""

from __future__ import annotations

import re
from datetime import date

from src.agent.proforma import (
    Insurer,
    PortfolioEvent,
    load_events,
    load_insurers,
    render_portfolio_notes,
)


def test_every_insurer_appears_once_with_a_group() -> None:
    insurers = load_insurers()
    codes = [insurer.entity_code for insurer in insurers]
    assert len(codes) == len(set(codes))
    # A spreadsheet round trip eats the leading zero, and the join then misses.
    assert all(re.fullmatch(r"\d{5}", code) for code in codes)
    assert all(insurer.group and insurer.name for insurer in insurers)


def test_caixa_holds_the_book_of_the_insurer_it_absorbed() -> None:
    group = {insurer.entity_code: insurer.group for insurer in load_insurers()}
    assert group["04421"] == group["08141"] == "Caixa"  # XS2 -> Caixa Vida e Previdência
    assert group["01481"] == group["05185"] == group["06572"]  # ex-Sompo, ex-Liberty, HDI


def test_events_reference_known_insurers_and_valid_codes() -> None:
    known = {insurer.entity_code for insurer in load_insurers()}
    for event in load_events():
        for code in (event.entity_code, event.counterparty_code):
            assert not code or code in known, event.description
        assert all(re.fullmatch(r"\d{4}", branch) for branch in event.branch_codes)
        assert event.month.day == 1
        assert event.description and not event.description.endswith(".")
        assert event.evidence
        assert not event.source_url or event.source_url.startswith("https://")


def test_in_pro_forma_agrees_with_the_group_table() -> None:
    # An event is neutralised exactly when both sides share a pro forma group.
    group = {insurer.entity_code: insurer.group for insurer in load_insurers()}
    for event in load_events():
        same_group = bool(event.entity_code and event.counterparty_code) and (
            group[event.entity_code] == group[event.counterparty_code]
        )
        assert event.in_pro_forma == same_group, event.description


def test_events_come_out_oldest_first() -> None:
    months = [event.month for event in load_events()]
    assert months == sorted(months)


def _event(event_type: str, *, in_pro_forma: bool) -> PortfolioEvent:
    return PortfolioEvent(
        month=date(2024, 9, 1),
        event_type=event_type,
        entity_code="1",
        counterparty_code="2",
        branch_codes=(),
        in_pro_forma=in_pro_forma,
        description="A incorpora B",
        evidence="ata",
        source_url="",
    )


def test_render_lists_only_groups_with_several_insurers() -> None:
    insurers = [
        Insurer("1", "Seguradora A", "Grupo", ""),
        Insurer("2", "Seguradora B", "Grupo", ""),
        Insurer("3", "Seguradora C", "Sozinha", ""),
    ]
    notes = render_portfolio_notes(insurers, [])
    assert "**Grupo**: Seguradora A (1), Seguradora B (2)" in notes
    assert "Sozinha" not in notes


def test_render_says_whether_the_reader_still_has_to_act() -> None:
    insurers: list[Insurer] = []
    neutral = render_portfolio_notes(insurers, [_event("incorporacao", in_pro_forma=True)])
    assert "- 2024-09 (incorporação): A incorpora B. Neutralizado" in neutral

    open_event = render_portfolio_notes(insurers, [_event("migracao_carteira", in_pro_forma=False)])
    assert "Não neutralizado" in open_event

    # An announced deal hasn't touched the figures: nothing to handle yet.
    announced = render_portfolio_notes(insurers, [_event("anunciado", in_pro_forma=False)])
    assert "ainda sem efeito nos dados" in announced
    assert "neutralizado" not in announced.lower()
