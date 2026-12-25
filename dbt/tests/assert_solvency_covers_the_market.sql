{# Warn (don't fail) when insurers that wrote 1% or more of the premium of a
   month aren't in fct_solvencia: their capital is missing from its file, or
   came as zero. Since 2020: until then the DPVAT consortium wrote premium, and
   it has no minimum capital. #}
{{ config(severity='warn') }}

select
    periodo_ref,
    sum(f.premio_emitido)                                as premio,
    sum(if(s.entity_code is null, f.premio_emitido, 0)) as premio_sem_capital
from {{ ref('fct_seguros') }} as f
left join {{ ref('fct_solvencia') }} as s using (periodo_ref, entity_code)
where periodo_ref >= '2020-01-01'
group by 1
having premio_sem_capital > 0.01 * premio
