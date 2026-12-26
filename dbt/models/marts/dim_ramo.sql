{# Ramo (line of business) code → name. Static lookup, 1 row per branch_code, even
   if SUSEP ever spells a name in two ways: the fact joins on it, and a repeated
   code would duplicate premium. #}
{{ config(materialized='table') }}

select
    trim(coramo)      as branch_code,
    max(trim(noramo)) as branch_name
from {{ source('susep_ses_bronze', 'ses_ramos') }}
where coramo is not null and trim(coramo) != ''
group by 1
