{# Savings that moved between companies at the client's request, typed. SUSEP
   doesn't document `tipo`. The balances do: what is left of their change after
   contributions, redemptions and yield follows D as money going out and R as
   money coming in, one to one. #}

select
    parse_date('%Y%m%d', damesano || '01') as periodo_ref,
    coenti                                 as entity_code,
    tipoplano                              as plano,
    upper(tipotransf)                      as tipo,
    {{ br_to_numeric('valor') }}           as valor
from {{ source('susep_ses_bronze', 'ses_transferencias') }}
