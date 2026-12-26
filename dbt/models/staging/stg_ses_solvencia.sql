{# Capital of each insurer, typed. Up to June 2019 a month can come in two
   pieces, so add them up. The two columns start in December 2016: the older ones
   of the source follow rules that no longer apply. #}

select
    parse_date('%Y%m%d', damesano || '01') as periodo_ref,
    coenti                                 as entity_code,
    {{ br_to_numeric('novopla') }}         as pla,
    {{ br_to_numeric('cmr') }}             as cmr
from {{ source('susep_ses_bronze', 'ses_solvencia') }}
