{# Events that break the comparison between periods: mergers, acquisitions,
   books that change hands and lines of business that change code.

   Hand-maintained in the seed eventos_carteira; this model only adds the
   insurers' names. `in_pro_forma` tells the two kinds apart: true when
   pro_forma_group already neutralises the event, false when whoever compares
   periods still has to handle it. ~15 rows. #}
{{ config(materialized='table') }}

with eventos as (
    select
        event_month,
        event_type,
        -- A blank CSV cell means "not applicable": always NULL here.
        nullif(trim(entity_code), '')       as entity_code,
        nullif(trim(counterparty_code), '') as counterparty_code,
        nullif(trim(branch_codes), '')      as branch_codes,
        in_pro_forma,
        description,
        evidence,
        nullif(trim(source_url), '')        as source_url
    from {{ ref('eventos_carteira') }}
)

select
    ev.event_month,
    ev.event_type,
    ev.entity_code,
    de.entity_name,
    de.pro_forma_group,
    ev.counterparty_code,
    para.entity_name     as counterparty_name,
    para.pro_forma_group as counterparty_group,
    ev.branch_codes,
    ev.in_pro_forma,
    ev.description,
    ev.evidence,
    ev.source_url
from eventos as ev
left join {{ ref('dim_entidade') }} as de   on de.entity_code = ev.entity_code
left join {{ ref('dim_entidade') }} as para on para.entity_code = ev.counterparty_code
