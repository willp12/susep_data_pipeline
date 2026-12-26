{# Warn (don't fail) when a code of the last 12 months has no name.

   The names come from files of their own (Ses_cias.csv and others). When those
   fall behind, new insurers show up in the reports as a code, which already
   happened to 9 of them. Older codes are left out: SUSEP dropped the names of
   dozens of ramos that nobody has written since the 2000s. #}
{{ config(severity='warn') }}

with recent as (
    select *
    from {{ ref('fct_seguros') }}
    where periodo_ref > (
        select date_sub(max(periodo_ref), interval 12 month) from {{ ref('fct_seguros') }}
    )
      and (premio_emitido != 0 or sinistro_ocorrido != 0)
),

codes as (
    select 'seguradora' as what, entity_code as code, entity_name as name, premio_emitido from recent
    union all
    select 'ramo', branch_code, branch_name, premio_emitido from recent
    union all
    select 'grupo de ramos', left(branch_code, 2), ramo_group_name, premio_emitido from recent
    union all
    select 'grupo econômico', economic_group_code, economic_group_name, premio_emitido from recent
)

select
    what,
    code,
    sum(premio_emitido) as premio_emitido
from codes
where name is null
group by what, code
