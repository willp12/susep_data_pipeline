"""Reads the market's pulse. Its two queries are the first ones of every edition."""

from __future__ import annotations

from datetime import date

from src.agent.sdk_tools import run_logged
from src.config import get_settings
from src.story.pulse import Pulse
from src.story.results import Result, month_name

_LINES = """\
WITH pulso AS (
  SELECT *
  FROM (SELECT linha, indicador, valor, normal, alerta
        FROM `{marts}.fct_pulso` WHERE periodo_ref = '{month}')
  PIVOT (ANY_VALUE(valor) AS valor, ANY_VALUE(normal) AS normal, ANY_VALUE(alerta) AS alerta
         FOR indicador IN ('crescimento', 'sinistralidade', 'comissao'))
)
SELECT linha, premio_emitido AS premio_12m, crescimento AS variacao_12m, pulso.* EXCEPT (linha)
FROM `{marts}.fct_indicadores` LEFT JOIN pulso USING (linha)
WHERE recorte = 'linha' AND janela = 12 AND periodo_ref = '{month}'
ORDER BY linha = 'Demais linhas', premio_12m DESC"""

_ALERTS = """\
SELECT linha, indicador, valor, normal, desvios, impacto, meses_em_alerta,
       principal_grupo, parte_do_grupo
FROM `{marts}.fct_pulso`
WHERE alerta AND periodo_ref = '{month}'
ORDER BY ABS(impacto) DESC"""


def read_pulse(latest_month: date) -> Pulse:
    """Runs after the query log is reset, so that these get a number like any other query."""
    until = month_name(latest_month)
    return Pulse(
        lines=_run(_LINES, latest_month, f"Pulso: cada linha e o seu normal, até {until}"),
        alerts=_run(_ALERTS, latest_month, f"Pulso: alertas de {until}"),
    )


def _run(template: str, month: date, purpose: str) -> Result:
    sql = template.format(marts=get_settings().gcp_bq_dataset_marts, month=month)
    result = run_logged(sql, purpose)
    return Result(result["query_no"], purpose, sql, result["rows"])
