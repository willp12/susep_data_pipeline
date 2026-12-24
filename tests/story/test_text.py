import pytest

from src.story.results import Reader
from src.story.text import fill
from tests.story._data import RESULTS


def _fill(text: str) -> tuple[str, list[str]]:
    reader = Reader(RESULTS)
    filled = fill(text, reader, "title").replace("\u00a0", " ")
    return filled, reader.problems


def test_references_become_numbers() -> None:
    text, problems = _fill(
        "O prêmio somou {q1.total:bi1} e a sinistralidade foi de {q2[last].bruta:pct1}"
    )
    assert text == "O prêmio somou R$ 389,2 bi e a sinistralidade foi de 51,5%"
    assert problems == []


@pytest.mark.parametrize(
    "text",
    [
        "A sinistralidade foi de 51,5%",
        "O prêmio somou R$ 389,2 bi",
        "Três grupos têm 45 pontos",
        "Cresceu 2,5x",
    ],
)
def test_a_typed_number_is_refused(text: str) -> None:
    _, problems = _fill(text)
    assert len(problems) == 1
    assert "was typed by hand" in problems[0]


@pytest.mark.parametrize(
    "text",
    [
        "No 3T26 e em out/26, contra 2024",
        "Nos 12 meses até out/26",
        "Desde 5 de março",
        "Do ramo 0994 para o 1392 (0977)",
        "Soma os ramos 0994, 1391 e 1392",
        "A Lei 14.905/2024 mudou a regra",
        "A Caixa incorporou a XS2",
        "IOF: Fenaprevi, 5/8/2026, insurancecorp.com.br/pt/2026/08/05/81883",
        "A edição de 21/12 leu outra coisa",
        "Ata em https://www.exemplo.com/atas/2024-08-30.pdf",
    ],
)
def test_periods_codes_and_names_are_not_data(text: str) -> None:
    _, problems = _fill(text)
    assert problems == []


def test_a_number_that_is_a_choice_can_be_written() -> None:
    assert _fill("Acima de {=50%} por dois trimestres") == ("Acima de 50% por dois trimestres", [])


def test_every_broken_reference_is_reported() -> None:
    text, problems = _fill("De {q1.soma:bi1} a {q9.total:bi1}, com {total} e {q1.total bi1}")
    assert text == "De ? a ?, com ? e ?"
    assert len(problems) == 4


@pytest.mark.parametrize(
    "text",
    [
        "O VGBL caiu {q3[VGBL].cresc:abs pct1}",
        "Com a queda de {q3[VGBL].cresc:abs pct1} do VGBL",
        "Automóvel cresceu {q3[Automóvel].cresc:pct1}",
        "A alta de quase {q2[last].var:pp1} em um ano",
        "A taxa subiu de {q2[first].bruta:pct1} para {q2[last].bruta:pct1}",
        "O VGBL encolheu mais de {q3[VGBL].cresc:abs pct0}",
        "Automóvel perdeu {q3[Automóvel].premio:bi1} para a concorrência",  # not a change
    ],
)
def test_a_verb_the_data_supports_passes(text: str) -> None:
    assert _fill(text)[1] == []


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("Automóvel caiu {q3[Automóvel].cresc:pct1}", '"caiu" but q3[Automóvel].cresc is 0.088'),
        ("O VGBL cresceu {q3[VGBL].cresc:pct1}", '"cresceu" but q3[VGBL].cresc is -0.084'),
        ("O VGBL caiu {q3[VGBL].cresc:pct1}", "print the size with abs"),
        ("Queda de {q2[last].var:pp1}", '"Queda de" but q2[last].var is 0.083'),
        (
            "A taxa caiu de {q2[first].bruta:pct1} para {q2[last].bruta:pct1}",
            "the data goes from 0.449 to 0.515",
        ),
    ],
)
def test_a_verb_the_data_contradicts_is_refused(text: str, complaint: str) -> None:
    _, problems = _fill(text)
    assert any(complaint in problem for problem in problems), problems
