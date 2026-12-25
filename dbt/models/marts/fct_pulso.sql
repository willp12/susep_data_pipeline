{# The market's vital signs: three rates per line of business and month, each one
   against what is normal for that line. The report prints them in every
   edition, and an alert is where its agent starts looking.

   1. Every rate is a ratio of two sums over 3 months: claims over earned
      premium, commission over the premium it is paid on, and written premium
      over that of a year before. Commission is paid on both regimes, and the
      capitalisation one (VGBL, life with savings) has no earned premium: its
      written premium counts instead.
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

with monthly as (
    select
        linha,
        pro_forma_group,
        periodo_ref,
        sum(premio_emitido)    as premio,
        sum(premio_ganho)      as ganho,
        sum(coalesce(premio_ganho, 0) + coalesce(premio_emitido_cap, 0)) as comissionado,
        sum(sinistro_ocorrido) as sinistro,
        sum(desp_com)          as comissao
    from {{ ref('fct_seguros') }}
    group by linha, pro_forma_group, periodo_ref
),

-- Every group in every month: the windows below count rows, and a group that
-- stopped writing has none.
grid as (
    select *
    from (select distinct linha, pro_forma_group from monthly)
    cross join (select distinct periodo_ref from monthly)
    left join monthly using (linha, pro_forma_group, periodo_ref)
),

quarters as (
    select
        linha,
        pro_forma_group,
        periodo_ref,
        sum(premio) over last_3   as premio,
        sum(ganho) over last_3    as ganho,
        sum(comissionado) over last_3 as comissionado,
        sum(sinistro) over last_3 as sinistro,
        sum(comissao) over last_3 as comissao,
        if(count(*) over year_ago = 3, sum(premio) over year_ago, null) as premio_ano_antes
    from grid
    where true  -- BigQuery wants one before a QUALIFY
    qualify count(*) over last_3 = 3
    window
        by_group as (partition by linha, pro_forma_group order by periodo_ref),
        last_3   as (by_group rows between 2 preceding and current row),
        year_ago as (by_group rows between 14 preceding and 12 preceding)
),

-- One row per rate, so that a single rule serves the three.
parts as (
    select linha, pro_forma_group, periodo_ref, rate.*
    from quarters
    cross join unnest([
        struct('sinistralidade' as indicador, sinistro as amount, ganho as base),
        struct('comissao', comissao, comissionado),
        struct('crescimento', premio, premio_ano_antes)
    ]) as rate
),

rates as (
    select
        linha,
        indicador,
        periodo_ref,
        sum(amount) as amount,
        sum(base)   as base,
        if(sum(base) > 0, sum(amount) / sum(base), null) as rate
    from parts
    group by linha, indicador, periodo_ref
),

with_history as (
    select
        *,
        array_agg(rate) over earlier as history,
        count(rate) over earlier     as windows
    from rates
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
        pro_forma_group,
        safe_divide(coalesce(p.amount, 0) - normal * coalesce(p.base, 0), impact) as share
    from parts as p
    join flagged as f using (linha, indicador, periodo_ref)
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
    -- A growth of 5% is stored as the ratio 1.05 up to here.
    rate - if(indicador = 'crescimento', 1, 0)   as valor,
    normal - if(indicador = 'crescimento', 1, 0) as normal,
    distance                                     as desvios,
    impact                                       as impacto,
    alert                                        as alerta,
    countif(alert) over (
        partition by linha, indicador, run order by periodo_ref
    )                                            as meses_em_alerta,
    leader.pro_forma_group                       as principal_grupo,
    leader.share                                 as parte_do_grupo
from runs
left join leaders using (linha, indicador, periodo_ref)
