{# Warn (don't fail) when a relevant insurer has no row in grupos_pro_forma.

   It still gets a label (its economic group or its own name), so nothing
   breaks; but a new insurer may belong to a group we already track, and a raw
   SUSEP name looks out of place next to the others. Relevant = R$ 50 million
   of issued premium in the last 12 months. #}
{{ config(severity='warn') }}

with bounds as (
    select date_sub(max(periodo_ref), interval 11 month) as cutoff
    from {{ ref('fct_seguros') }}
)

select
    f.entity_code,
    any_value(f.entity_name)         as entity_name,
    any_value(f.economic_group_name) as economic_group_name,
    sum(f.premio_emitido)            as premio_emitido_12m
from {{ ref('fct_seguros') }} as f
cross join bounds as b
left join {{ ref('grupos_pro_forma') }} as g on g.entity_code = f.entity_code
where g.entity_code is null
  and f.periodo_ref >= b.cutoff
group by f.entity_code
having sum(f.premio_emitido) >= 50e6
