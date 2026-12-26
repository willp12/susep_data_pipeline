"""What a title is about: the lines of business, the other subjects and the groups it names.

The long memory of the agents rests on this. The manifest has the titles of
every edition, so reading them says what was covered, without a new file to
keep and without leaving the old editions out.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache

from src.agent.proforma import load_insurers

# The keys are the lines of `fct_seguros.linha`, and new editions use those names.
# The rest is how the first 74 editions wrote them: by ramo, and often by its code.
LINES = {
    "VGBL": r"VGBL|(?<!Vida e )Previdência|0994|1392",
    "Automóvel": r"Automóve\w+|Auto(?!/)|Casco|RCFV|APP|05[2-5]\d",
    "Pessoas Coletivo": r"Pessoas Coletivo|Vida em Grupo|Prestamista(?! Ind)|EFPC"
    r"|Acidentes Pessoais Coletivo|09(?:29|77|8[24]|93)",
    "Pessoas Individual": r"Pessoas Individual|Vida Individual|Prestamista Individual|Viagem"
    r"|Acidentes Pessoais(?! Col)|Microsseguros?|13(?!92)\d\d",
    "Patrimonial massificado": r"Patrimonial|Residencial|Condomínio|Empresarial|011[468]",
    "Rural": r"Rural|Agrícola|Pecuário|Penhor|Florestas|11\d\d",
    "Grandes riscos": r"Grandes Riscos|Riscos Nomeados|0196",
    "Habitacional": r"Habitacional|106\d",
    "Riscos diversos": r"Riscos Diversos(?! Fin)|0171",
    "Garantia": r"Garantias?(?! Estendida)|Riscos Financeiros|0775",
    "Transportes": r"Transportes?|RCTR|Cargo|06\d\d",
    "Responsabilidade civil": r"Responsabilidades?|RC (?:Geral|Profissional)|D&O|Cyber|03\d\d",
    "Garantia estendida": r"Garantia Estendida|0195",
    "Crédito": r"Crédito(?! imob| rural)|Riscos Financeiros|0748",
    "Fiança locatícia": r"Fiança|Riscos Financeiros|0746",
    "Demais linhas": r"Demais linhas|Petróleo|Nuclear(?:es)?|Lucros Cessantes|Engenharia|Marítimos?"
    r"|Aeron\w+|Aviação|DPVAT|Capitalização",
}

# Subjects that cut across the lines, each with a mart of its own.
SUBJECTS = {
    "Estados": r"Estados?|Regi(?:ão|ões)|Norte|Nordeste|Centro-Oeste|Sudeste|Sul(?! Am)"
    r"|Acre|Alagoas|Amapá|Amazonas|(?<!Aliança da )Bahia|Ceará|Distrito Federal|Espírito Santo"
    r"|Goiás|Maranhão|Mato Grosso|Minas Gerais|Pará|Paraíba|Paraná|Pernambuco|Piauí"
    r"|Rio de Janeiro|Rondônia|Roraima|Santa Catarina|São Paulo|Sergipe|Tocantins",
    "Solvência": r"Solvência|Capital (?:mínimo|regulatório)",
    "Provisões": r"Provis(?:ão|ões)|Reservas?",
    "Captação do VGBL": r"Captação|Resgates?|Portabilidade",
}

# Other names the groups of `pro_forma_group` went by in the first editions.
_ALIASES = {
    "Aliança do Brasil": "Brasilseg",
    "BBMAPFRE": "Brasilseg",
    "XS2": "Caixa",
    "XS3": "Caixa",
    "TALANX": "HDI/Yelum",
    "Liberty": "HDI/Yelum",
    "Indiana": "HDI/Yelum",
    "Azul": "Porto",
    "Alfa": "Safra",
    "BTG": "BTG Pactual",
    "Metropolitan Life": "MetLife",
    "Sul America": "SulAmérica",
    "Tokio": "Tokio Marine",
}


def topics_in(text: str) -> set[str]:
    """Lines and subjects named in the text."""
    topics = LINES | SUBJECTS
    return {topic for topic, names in topics.items() if re.search(rf"\b(?:{names})\b", text, re.I)}


def groups_in(text: str) -> set[str]:
    """Groups named in the text. Some are common words (junto, caixa), so a capital is needed."""
    pattern, groups = _groups()
    return {groups[m[0].casefold()] for m in pattern.finditer(text) if m[0][0].isupper()}


@cache
def _groups() -> tuple[re.Pattern[str], Mapping[str, str]]:
    names = {name: insurer.group for insurer in load_insurers() for name in _names(insurer.group)}
    groups = {name.casefold(): group for name, group in (names | _ALIASES).items()}
    longest_first = sorted(groups, key=len, reverse=True)  # Zurich Santander before Zurich
    return re.compile(rf"\b(?:{'|'.join(map(re.escape, longest_first))})\b", re.I), groups


def _names(group: str) -> list[str]:
    """HDI/Yelum goes by either name."""
    return group.split("/")
