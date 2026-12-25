{# The market's vital signs: three rates per line of business and month, each one
   against what is normal for that line. The report prints them in every
   edition, and an alert is where its agent starts looking.

   1. Every rate covers 3 months and comes from fct_indicadores: loss ratio,
      commission and growth.
   2. Normal is the median of the 36 windows that end 3 to 38 months earlier.
      The gap keeps the window under test out of its own yardstick.
   3. An alert has to be both unusual and big: at least 3 standard deviations
      and R$ 200 million away from normal. The deviation is the robust one
      (1.4826 x the median absolute deviation), because one catastrophe in the
      history would inflate the usual one and hide the next.

   Over the 36 months to Oct 2026 this gives a new alert every two or three
   months: the floods of 2024, the tax on VGBL of 2025, the commission of credit
   life and the claims of credit insurance in 2026. Looser limits mostly add the
   commission of small lines.

   Groups are pro forma, so a merger isn't an anomaly. #}

{{ config(materialized='table', cluster_by=['linha', 'indicador']) }}

{% set windows = 36 %}
{% set fewest_windows = 24 %}
{% set deviations = 3 %}
{% set smallest_impact = 200000000 %}

-- One row per rate, so that a single rule serves the three. `base` is what the
-- rate is a fraction of: it turns a distance into money.
with rates as (
    select
        recorte,
        linha,
        pro_forma_group,
        periodo_ref,
        r.*
    from {{ ref('fct_indicadores') }}
    cross join unnest([
        struct(
            'sinistralidade' as indicador,
            sinistralidade as rate,
            sinistro_ocorrido as amount,
            premio_ganho as base
        ),
        struct('comissao', comissao, desp_com, {{ commission_base() }}),
        struct(
            'crescimento',
            crescimento,
            premio_emitido - premio_emitido_ano_antes,
            premio_emitido_ano_antes
        )
    ]) as r
    where janela = 3 and recorte in ('linha', 'grupo na linha')
),

with_history as (
    select
        * except (recorte, pro_forma_group),
        array_agg(rate) over earlier as history,
        count(rate) over earlier     as windows
    from rates
    where recorte = 'linha'
    window earlier as (
        partition by linha, indicador
        order by periodo_ref
        rows between {{ windows + 2 }} preceding and 3 preceding
    )
),

with_normal as (
    select
        *,
        cast(
            (select percentile_cont(h, 0.5) over () from unnest(history) as h limit 1) as numeric
        ) as normal
    from with_history
    where rate is not null and windows >= {{ fewest_windows }}
),

measured as (
    select
        * except (history, windows),
        amount - normal * base as impact,
        safe_divide(
            rate - normal,
            1.4826 * (
                select percentile_cont(abs(h - normal), 0.5) over ()
                from unnest(history) as h
                limit 1
            )
        ) as distance
    from with_normal
),

flagged as (
    select
        *,
        coalesce(
            abs(distance) >= {{ deviations }} and abs(impact) >= {{ smallest_impact }}, false
        ) as alert
    from measured
),

-- Months in a row: a month without an alert starts a new count.
runs as (
    select
        *,
        countif(not alert) over (partition by linha, indicador order by periodo_ref) as run
    from flagged
),

-- How much of the distance from normal comes from each group. One that stopped
-- writing still counts: it may be the whole fall.
shares as (
    select
        linha,
        indicador,
        periodo_ref,
        g.pro_forma_group,
        safe_divide(g.amount - f.normal * g.base, f.impact) as share
    from rates as g
    join flagged as f using (linha, indicador, periodo_ref)
    where g.recorte = 'grupo na linha'
),

leaders as (
    select
        linha,
        indicador,
        periodo_ref,
        array_agg(struct(pro_forma_group, share) order by share desc limit 1)[offset(0)] as leader
    from shares
    group by linha, indicador, periodo_ref
)

select
    linha,
    indicador,
    periodo_ref,
    rate                   as valor,
    normal,
    distance               as desvios,
    impact                 as impacto,
    alert                  as alerta,
    countif(alert) over (
        partition by linha, indicador, run order by periodo_ref
    )                      as meses_em_alerta,
    leader.pro_forma_group as principal_grupo,
    leader.share           as parte_do_grupo
from runs
left join leaders using (linha, indicador, periodo_ref)
