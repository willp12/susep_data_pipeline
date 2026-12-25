{# Direct premium and claims by state, typed. A few codes of the source are in
   lower case. The amounts net of reinsurance stay in bronze: they changed
   meaning in December 2013, and salvage and recoveries have been zero since. #}

select
    parse_date('%Y%m%d', damesano || '01') as periodo_ref,
    upper(uf)                              as uf,
    coenti                                 as entity_code,
    ramos                                  as branch_code,
    {{ br_to_numeric('premio_dir') }}      as premio,
    {{ br_to_numeric('sin_dir') }}         as sinistro
from {{ source('susep_ses_bronze', 'ses_uf') }}
