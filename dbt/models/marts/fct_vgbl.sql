{# Where the money of VGBL comes from and goes to, by insurer and month.

   VGBL is savings: its premium is what clients put in, and says nothing of what
   they take out. Contributions come from the fact table, and the rest from three
   files of their own. #}

{{ config(materialized='table') }}

with flows as (
    select
        'aportes' as source, periodo_ref, entity_code,
        premio_emitido as aportes, 0 as resgates,
        0 as portabilidade_recebida, 0 as portabilidade_cedida, 0 as saldo
    from {{ ref('fct_seguros') }}
    where linha = 'VGBL'

    union all

    select
        'resgates', periodo_ref, entity_code,
        0, coalesce(resgate_total, 0) + coalesce(resgate_parcial, 0) + coalesce(pagamento_programado, 0),
        0, 0, 0
    from {{ ref('stg_ses_vgbl_resgates') }}

    union all

    select
        'portabilidade', periodo_ref, entity_code,
        0, 0, if(tipo = 'R', valor, 0), if(tipo = 'D', valor, 0), 0
    from {{ ref('stg_ses_transferencias') }}
    where plano = 'VGBL'

    union all

    select 'saldo', periodo_ref, entity_code, 0, 0, 0, 0, saldo
    from {{ ref('stg_ses_vgbl_fundos') }}
),

complete as (
    {# A month that one of the files doesn't have yet would show contributions
       and no withdrawals: a flood of new money that never came. #}
    select min(last_month) as last_month
    from (select max(periodo_ref) as last_month from flows group by source)
),

months as (
    select
        periodo_ref,
        entity_code,
        sum(aportes)                as aportes,
        sum(resgates)               as resgates,
        sum(portabilidade_recebida) as portabilidade_recebida,
        sum(portabilidade_cedida)   as portabilidade_cedida,
        sum(saldo)                  as saldo
    from flows
    where periodo_ref between '2014-01-01' and (select last_month from complete)
    group by 1, 2
)

select
    m.periodo_ref,
    m.entity_code,
    e.entity_name,
    coalesce(e.pro_forma_group, m.entity_code) as pro_forma_group,
    m.aportes,
    m.resgates,
    m.aportes - m.resgates                     as captacao_liquida,
    m.portabilidade_recebida,
    m.portabilidade_cedida,
    m.saldo
from months as m
left join {{ ref('dim_entidade') }} as e using (entity_code)
where m.aportes != 0 or m.resgates != 0 or m.saldo != 0
    or m.portabilidade_recebida != 0 or m.portabilidade_cedida != 0
