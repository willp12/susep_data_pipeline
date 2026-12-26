{# Technical provisions: what the insurers set aside to pay what they already
   owe, at the end of each month.

   The dozen provisions of the source fall in four parts that add up to the
   total. It matches the balance sheets SUSEP publishes only with ppngrvne added
   to ppng, and rec_ibner to the other recoverables, so none contains another. #}

{{ config(
    materialized='table',
    partition_by={'field': 'periodo_ref', 'data_type': 'date', 'granularity': 'month'},
    cluster_by=['entity_code', 'branch_code']
) }}

with parts as (
    select
        periodo_ref,
        entity_code,
        branch_code,
        sum(ppng + ppngretro + ppngrvne)            as provisao_premios,
        sum(psl + ibnr + ibner)                     as provisao_sinistros,
        sum(provbenefconceder + provbenefconcedido) as provisao_beneficios,
        sum(pdr + pcc + pip + pda + pcp + outras)   as outras_provisoes,
        sum(rec_sinliq + rec_ibnr + rec_ibner)      as recuperavel_resseguro
    from {{ ref('stg_ses_provisoes') }}
    where periodo_ref >= '2014-01-01'
    group by 1, 2, 3
)

select
    p.periodo_ref,
    coalesce(c.segmento, 'Danos')              as segmento,
    coalesce(c.linha, 'Demais linhas')         as linha,
    p.branch_code,
    r.branch_name,
    p.entity_code,
    e.entity_name,
    coalesce(e.pro_forma_group, p.entity_code) as pro_forma_group,
    p.provisao_premios + p.provisao_sinistros + p.provisao_beneficios + p.outras_provisoes
        as provisao_total,
    p.provisao_premios,
    p.provisao_sinistros,
    p.provisao_beneficios,
    p.outras_provisoes,
    p.recuperavel_resseguro
from parts as p
left join {{ ref('dim_cnseg') }}    as c using (branch_code)
left join {{ ref('dim_ramo') }}     as r using (branch_code)
left join {{ ref('dim_entidade') }} as e using (entity_code)
where greatest(
    abs(p.provisao_premios), abs(p.provisao_sinistros), abs(p.provisao_beneficios),
    abs(p.outras_provisoes), abs(p.recuperavel_resseguro)
) > 0
