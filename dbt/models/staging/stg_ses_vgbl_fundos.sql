{# What each insurer holds in VGBL funds at the end of the month, typed. #}

select
    parse_date('%Y%m%d', damesano || '01') as periodo_ref,
    coenti                                 as entity_code,
    {{ br_to_numeric('fundos') }}          as saldo
from {{ source('susep_ses_bronze', 'ses_vgbl_fundos') }}
