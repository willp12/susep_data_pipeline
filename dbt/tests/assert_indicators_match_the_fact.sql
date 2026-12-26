{# Every way of cutting the market holds the whole market: the premium and the
   claims of each cut in the latest 12 months, and the premium of the year
   before, add up to those of fct_seguros. A month left out of a window, a ramo
   counted twice or a cut that lost a group would show here. #}

with latest as (
    select max(periodo_ref) as periodo_ref from {{ ref('fct_seguros') }}
),

fact as (
    select
        with_vgbl,
        sum(if(is_year_ago, 0, premio_emitido))    as premio_emitido,
        sum(if(is_year_ago, premio_emitido, 0))    as premio_emitido_ano_antes,
        sum(if(is_year_ago, 0, sinistro_ocorrido)) as sinistro_ocorrido
    from (
        select
            f.*,
            f.periodo_ref <= date_sub(l.periodo_ref, interval 12 month) as is_year_ago
        from {{ ref('fct_seguros') }} as f
        cross join latest as l
        where f.periodo_ref > date_sub(l.periodo_ref, interval 24 month)
    )
    cross join unnest([true, false]) as with_vgbl
    where with_vgbl or linha != 'VGBL'
    group by with_vgbl
),

cuts as (
    select
        recorte,
        not ends_with(recorte, 'sem VGBL') as with_vgbl,
        sum(premio_emitido)                as premio_emitido,
        sum(premio_emitido_ano_antes)      as premio_emitido_ano_antes,
        sum(sinistro_ocorrido)             as sinistro_ocorrido
    from {{ ref('fct_indicadores') }}
    join latest using (periodo_ref)
    where janela = 12
    group by recorte
),

compared as (
    select
        c.recorte,
        c.premio_emitido - f.premio_emitido                     as premium_off_by,
        c.premio_emitido_ano_antes - f.premio_emitido_ano_antes as premium_year_ago_off_by,
        c.sinistro_ocorrido - f.sinistro_ocorrido               as claims_off_by
    from cuts as c
    join fact as f using (with_vgbl)
)

select *
from compared
where premium_off_by != 0 or premium_year_ago_off_by != 0 or claims_off_by != 0
