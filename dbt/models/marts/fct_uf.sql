{# Direct premium and claims by state. The source is a file of its own, and a
   data test checks that its premium is that of fct_seguros spread over the
   states. More than half of its rows are zeros, left out here. #}

{{ config(
    materialized='table',
    partition_by={'field': 'periodo_ref', 'data_type': 'date', 'granularity': 'month'},
    cluster_by=['uf', 'branch_code']
) }}

select
    u.periodo_ref,
    u.uf,
    case
        when u.uf in ('AC', 'AM', 'AP', 'PA', 'RO', 'RR', 'TO') then 'Norte'
        when u.uf in ('AL', 'BA', 'CE', 'MA', 'PB', 'PE', 'PI', 'RN', 'SE') then 'Nordeste'
        when u.uf in ('DF', 'GO', 'MS', 'MT') then 'Centro-Oeste'
        when u.uf in ('ES', 'MG', 'RJ', 'SP') then 'Sudeste'
        when u.uf in ('PR', 'RS', 'SC') then 'Sul'
    end                                        as regiao,
    coalesce(c.segmento, 'Danos')              as segmento,
    coalesce(c.linha, 'Demais linhas')         as linha,
    u.branch_code,
    r.branch_name,
    u.entity_code,
    e.entity_name,
    coalesce(e.pro_forma_group, u.entity_code) as pro_forma_group,
    sum(u.premio)                              as premio,
    sum(u.sinistro)                            as sinistro
from {{ ref('stg_ses_uf') }} as u
left join {{ ref('dim_cnseg') }}    as c using (branch_code)
left join {{ ref('dim_ramo') }}     as r using (branch_code)
left join {{ ref('dim_entidade') }} as e using (entity_code)
where u.periodo_ref >= '2014-01-01'
group by all
having premio != 0 or sinistro != 0
