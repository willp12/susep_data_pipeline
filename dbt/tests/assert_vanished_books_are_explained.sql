{# Warn (don't fail) when an insurer's book vanishes and no event explains it.

   This is how a merger looks in the data: XS2 wrote about R$ 290 million a
   month until August 2024 and nothing in September, when the same volume
   showed up at Caixa Vida e Previdência. Read without that, the receiving side
   "grew 172%" in credit life in two years; the two books together had halved.
   A returned row is a candidate for eventos_carteira and, if the group
   changed, for grupos_pro_forma.

   Rule: an insurer that averaged at least R$ 5 million a month in the 12
   months before the last 3, and kept less than 15% of it in the last 3. Run
   month by month over 2021-2026 it flags every book that moved between
   insurers in the period, and about one false alarm a year (insurers with a
   few large contracts). #}
{{ config(severity='warn') }}

with mensal as (
    select
        entity_code,
        periodo_ref,
        any_value(entity_name)      as entity_name,
        any_value(pro_forma_group)  as pro_forma_group,
        sum(premio_emitido)         as premio
    from {{ ref('fct_seguros') }}
    group by entity_code, periodo_ref
),

bounds as (
    select max(periodo_ref) as ultimo from mensal
),

janelas as (
    select
        m.entity_code,
        any_value(m.entity_name)     as entity_name,
        any_value(m.pro_forma_group) as pro_forma_group,
        sum(if(m.periodo_ref > date_sub(b.ultimo, interval 3 month), m.premio, 0)) / 3 as media_3m,
        sum(if(m.periodo_ref <= date_sub(b.ultimo, interval 3 month), m.premio, 0)) / 12 as media_anterior
    from mensal as m
    cross join bounds as b
    where m.periodo_ref > date_sub(b.ultimo, interval 15 month)
    group by m.entity_code
)

select j.*
from janelas as j
left join {{ ref('eventos_carteira') }} as ev on ev.entity_code = j.entity_code
where ev.entity_code is null
  and j.media_anterior >= 5e6
  and j.media_3m < 0.15 * j.media_anterior
