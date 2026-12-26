{# Money that policyholders took out of VGBL, typed. A month can come in pieces,
   each with one of the amounts, so add them up. #}

select
    parse_date('%Y%m%d', damesano || '01')      as periodo_ref,
    coenti                                      as entity_code,
    {{ br_to_numeric('resg_total') }}           as resgate_total,
    {{ br_to_numeric('resg_parcial') }}         as resgate_parcial,
    {{ br_to_numeric('resg_pag_programado') }}  as pagamento_programado
from {{ source('susep_ses_bronze', 'ses_vgbl_resgates') }}
