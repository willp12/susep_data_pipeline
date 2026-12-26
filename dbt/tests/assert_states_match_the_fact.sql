{# Warn (don't fail) when the premium by state isn't the one of the fact table,
   which comes from another file, month by month. Since 2020: the file by state
   lacks part of the first months of 2019. #}
{{ config(severity='warn') }}

with states as (
    select periodo_ref, sum(premio) as premio
    from {{ ref('fct_uf') }}
    group by 1
),

fact as (
    select
        periodo_ref,
        sum(coalesce(premio_direto, 0) + coalesce(premio_emitido_cap, 0)) as premio
    from {{ ref('fct_seguros') }}
    where periodo_ref >= '2020-01-01'
    group by 1
)

select periodo_ref, s.premio as premio_uf, f.premio
from fact as f
left join states as s using (periodo_ref)
where s.premio is null or abs(s.premio - f.premio) > 0.005 * f.premio
