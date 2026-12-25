{# Capital of the insurers against the minimum the regulator asks for, month by
   month since December 2016, when both columns start in the source.

   Only companies that wrote premium in the last 12 months: the file also has
   reinsurers, capitalisation and pension companies, and insurers in run-off. #}

{{ config(materialized='table') }}

with capital as (
    select
        periodo_ref,
        entity_code,
        sum(pla) as pla,
        sum(cmr) as cmr
    from {{ ref('stg_ses_solvencia') }}
    where periodo_ref >= '2016-12-01'
    group by 1, 2
),

premium as (
    select
        c.periodo_ref,
        c.entity_code,
        sum(f.premio_emitido) as premio_12m
    from capital as c
    inner join {{ ref('fct_seguros') }} as f
        on f.entity_code = c.entity_code
        and f.periodo_ref between date_sub(c.periodo_ref, interval 11 month) and c.periodo_ref
    group by 1, 2
)

select
    c.periodo_ref,
    c.entity_code,
    e.entity_name,
    coalesce(e.pro_forma_group, c.entity_code) as pro_forma_group,
    p.premio_12m,
    c.pla,
    c.cmr,
    c.pla - c.cmr as folga,
    c.pla / c.cmr as cobertura
from capital as c
inner join premium as p using (periodo_ref, entity_code)
left join {{ ref('dim_entidade') }} as e using (entity_code)
where c.cmr > 0 and p.premio_12m > 0
