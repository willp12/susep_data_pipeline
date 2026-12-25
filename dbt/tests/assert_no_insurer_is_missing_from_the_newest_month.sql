{# Warn (don't fail) when an insurer of some size has nothing in the newest month.

   It is either a merger, as when XS2 stopped in September 2024 with R$ 291
   million a month, or an insurer that is late to report, and then the month is
   incomplete and the market seems to shrink. Whoever reads the warning can tell
   which. assert_vanished_books_are_explained looks for the first kind only, and
   takes up to three months to see it.

   Rule: at least R$ 20 million a month on average in the 3 months before, and
   neither written nor earned premium in the newest. Run month by month over
   2014-2026 it flags 16 insurers, and none of them came back. One whose book
   moved in these months, according to eventos_carteira, is left out. #}
{{ config(severity='warn') }}

with mensal as (
    select
        periodo_ref,
        entity_code,
        any_value(entity_name)                       as entity_name,
        sum(premio_emitido)                          as premio,
        sum(abs(premio_emitido) + abs(premio_ganho)) as movimento
    from {{ ref('fct_seguros') }}
    group by periodo_ref, entity_code
),

newest as (
    select max(periodo_ref) as mes from mensal
),

missing as (
    select
        n.mes,
        m.entity_code,
        any_value(m.entity_name)                        as entity_name,
        sum(if(m.periodo_ref < n.mes, m.premio, 0)) / 3 as media_antes
    from mensal as m
    cross join newest as n
    where m.periodo_ref > date_sub(n.mes, interval 4 month)
    group by n.mes, m.entity_code
    having media_antes >= 20e6
       and sum(if(m.periodo_ref = n.mes, m.movimento, 0)) = 0
)

select x.*
from missing as x
left join {{ ref('eventos_carteira') }} as ev
    on ev.entity_code = x.entity_code
    and ev.event_type in ('incorporacao', 'migracao_carteira')
    and ev.event_month > date_sub(x.mes, interval 4 month)
where ev.entity_code is null
