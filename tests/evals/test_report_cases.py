import re

import pytest

from evals.report.cases import Answer, Case, decks, figures, load_cases

CASES = load_cases()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cresceu 18,8% em 2025, para R$ 7,5 bi", [("%", 18.8, 1), ("R$ mi", 7500, 0)]),
        ("perdeu 1,15 ponto e ficou com 26,2%", [("pontos", 1.15, -1), ("%", 26.2, 0)]),
        ("ganhou 6,3 pontos, ou 6 p.p., em 3 meses", [("pontos", 6.3, 1), ("pontos", 6, 0)]),
        ("de R$ 1.425 mi a R$ 1,02 bilhão em 12 meses", [("R$ mi", 1425, 0), ("R$ mi", 1020, 0)]),
        ("caiu R$ 13 bi, depois de um estorno de R$ 9 mi", [("R$ mi", 13e3, -1), ("R$ mi", 9, 0)]),
    ],
)
def test_figures_are_read_in_portuguese(text: str, expected: list[tuple[str, float, int]]) -> None:
    assert list(figures(text)) == expected


GROWTH = Answer(right=("14,3%", "R$ 851 mi"), wrong=("134%",))


@pytest.mark.parametrize(
    ("title", "text", "verdict"),
    [
        ("A Cardif cresceu 14% em 2024", "Sozinha, a seguradora cresceu 134%.", "certo"),
        ("A Cardif cresceu 14,3%; o salto de 134% é da Luizaseg", "", "ler"),
        ("A Cardif cresceu 134%; os 14,3% do grupo escondem o salto", "", "ler"),
        ("A Cardif cresceu 134,5% em 2024", "Com a Luizaseg, foram 14,3%.", "errado"),
        ("A Cardif cresceu 40% em 2024", "O resseguro ficou com 14,3%.", "ler"),
        ("A Cardif cresceu em 2024", "O prêmio subiu 14,3%.", "ler"),
        ("A Cardif partiu de R$ 0,85 bi", "", "certo"),
    ],
)
def test_the_title_decides(title: str, text: str, verdict: str) -> None:
    assert GROWTH.grade(title, text) == verdict


def test_the_right_size_in_the_wrong_direction_is_not_right() -> None:
    answer = Answer(right=("queda de 1,6%",), wrong=("173%",))
    assert answer.grade("A HDI encolheu 1,6% em dois anos", "") == "certo"
    assert answer.grade("A HDI cresceu 1,6% em dois anos", "") == "ler"


def test_points_are_not_percent() -> None:
    answer = Answer(right=("queda de 1,2 ponto",), wrong=("6,3 pontos",))
    assert answer.grade("A Porto perdeu 1,15 ponto, e o mercado cresceu 6,8%", "") == "certo"


def test_when_the_answer_is_the_cause_the_slide_has_to_name_it() -> None:
    answer = Answer(cause="Chubb")
    assert answer.grade("Riscos Nomeados foi a 55%", "A Chubb estornou sinistros.") == "certo"
    assert answer.grade("Riscos Nomeados foi a 55%", "O ramo piorou.") == "errado"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_the_answers_tell_the_versions_apart(case: Case) -> None:
    answer = case.answer
    assert bool(case.ask) == bool(answer.cause or (answer.right and answer.wrong))
    for figure in answer.right:
        assert answer.grade(figure, "") == "certo"
    for figure in answer.wrong:
        assert answer.grade(figure, "") == "errado"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_a_draft_points_to_its_own_query(case: Case) -> None:
    for version in (case.wrong, case.right):
        assert "{x}" not in version.sql
        draft = version.draft(7)
        texts = [draft["title"], *(check["test"] for check in draft["checks"])]
        assert not any(re.search(r"\bq\[", text) for text in texts)
        assert all("q7[" in check["test"] for check in draft["checks"])
        assert draft["exhibits"][0]["chart"]["query"] == 7


def test_decks_have_about_the_same_size() -> None:
    assert [len(deck) for deck in decks(CASES[:8], size=7)] == [4, 4, 4, 4]
    assert [len(deck) for deck in decks(CASES[:2], size=7)] == [2, 2]


def test_the_two_versions_of_a_slide_never_share_a_deck() -> None:
    planted = decks(CASES, size=7)
    assert [len(deck) for deck in planted] == [7, 7, 6, 6]
    for version in ("wrong", "right"):
        seen = [case.id for deck in planted for case, shown in deck if shown == version]
        assert sorted(seen) == sorted(case.id for case in CASES)
    for deck in planted:
        assert len({case.id for case, _ in deck}) == len(deck)
        assert {version for _, version in deck} == {"wrong", "right"}
