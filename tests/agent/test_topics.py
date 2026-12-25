import re
from pathlib import Path

import pytest

from src.agent.proforma import load_insurers
from src.agent.topics import _ALIASES, LINES, SUBJECTS, groups_in, topics_in

_MARTS = Path(__file__).parents[2] / "dbt" / "models" / "marts"


def test_the_lines_are_the_ones_of_the_mart() -> None:
    sql = (_MARTS / "dim_cnseg.sql").read_text(encoding="utf-8")
    case = sql[sql.index("    case") : sql.index("end as linha")]
    named = re.findall(r"(?:then|else) '([^']+)'", case)
    passed_on = [name for names in re.findall(r"in \(([^)]+)\)", case) for name in names.split(",")]
    assert set(LINES) == {*named, *(name.strip(" '") for name in passed_on)}


@pytest.mark.parametrize("line", LINES)
def test_a_line_answers_to_its_own_name(line: str) -> None:
    assert topics_in(f"O prêmio de {line} caiu") == {line}


@pytest.mark.parametrize("subject", SUBJECTS)
def test_so_does_a_subject(subject: str) -> None:
    assert subject in topics_in(subject)


@pytest.mark.parametrize(
    ("title", "topics"),
    [
        ("No Paraná, os sinistros de Rural passaram do prêmio", {"Estados", "Rural"}),
        ("O Nordeste cresceu o dobro do Sul", {"Estados"}),
        ("Sul América cresce para 5º lugar", set()),
        ("Aliança da Bahia dobra de tamanho", set()),
        ("Três seguradoras estão abaixo do capital mínimo", {"Solvência"}),
        ("Os resgates levaram o que o VGBL captou", {"Captação do VGBL", "VGBL"}),
        ("RC Geral libera R$ 209 mi em reservas", {"Provisões", "Responsabilidade civil"}),
    ],
)
def test_subjects_cut_across_the_lines(title: str, topics: set[str]) -> None:
    assert topics_in(title) == topics


def test_every_region_of_the_mart_is_recognised() -> None:
    sql = (_MARTS / "fct_uf.sql").read_text(encoding="utf-8")
    for region in re.findall(r"then '([^']+)'", sql):
        assert topics_in(f"O {region} cresceu") == {"Estados"}


@pytest.mark.parametrize(
    ("title", "lines"),
    [
        ("AIG sozinha responde por 31% do sinistro ocorrido do 0748", {"Crédito"}),
        ("Penhor Rural (1162): primeiro sinal de desaceleração do crédito rural", {"Rural"}),
        ("O seguro que acompanha o boom do crédito imobiliário", set()),
        ("BRADESCO Auto/RE quase não paga comissão em Habitacional", {"Habitacional"}),
        ("CAIXA VIDA E PREVIDÊNCIA construiu R$ 1,16 bi do zero", set()),
        ("Previdência Aberta perde R$ 5,5 bi em 12 meses", {"VGBL"}),
        ("Prestamista Individual (1377) virou o mais quente", {"Pessoas Individual"}),
        ("Garantia Estendida e D&O sobem", {"Garantia estendida", "Responsabilidade civil"}),
        ("Riscos Financeiros é o 5º maior grupo", {"Garantia", "Crédito", "Fiança locatícia"}),
        ("Riscos Diversos Financeiros são dois mercados", set()),
        ("O prêmio de 2025 foi recorde: R$ 204,7 bi", set()),
    ],
)
def test_the_first_editions_named_lines_by_ramo(title: str, lines: set[str]) -> None:
    assert topics_in(title) == lines


@pytest.mark.parametrize(
    ("title", "groups"),
    [
        ("TALANX triplicou a participação", {"HDI/Yelum"}),
        ("HDI e YELUM pioraram em paralelo", {"HDI/Yelum"}),
        ("ZURICH SANTANDER encolhe e ZURICH cresce", {"Zurich Santander", "Zurich"}),
        ("BBMAPFRE recua em toda a linha", {"Brasilseg"}),
        ("XS3 SEGUROS ultrapassa a CAIXA", {"Caixa"}),
        ("A Caixa cresceu junto com a caixa das famílias", {"Caixa"}),
        ("METROPOLITAN LIFE e Tokio Marine pagam mais", {"MetLife", "Tokio Marine"}),
    ],
)
def test_groups_answer_to_old_and_new_names(title: str, groups: set[str]) -> None:
    assert groups_in(title) == groups


def test_every_alias_is_of_a_group_that_exists() -> None:
    assert set(_ALIASES.values()) <= {insurer.group for insurer in load_insurers()}
