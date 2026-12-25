{# Warn (don't fail) when the files of VGBL disagree, month by month:

     * a flow is zero, because its file came without it;
     * the provision insurers keep for VGBL, which comes from another file, isn't
       the balance of the funds;
     * the balance isn't that of the month before, plus what came in, minus what
       went out, plus a yield that makes sense. It has been between -2.2% and 1.4%. #}
{{ config(severity='warn') }}

with market as (
    select
        periodo_ref,
        sum(saldo) as saldo,
        sum(captacao_liquida + portabilidade_recebida - portabilidade_cedida) as entrada,
        least(
            sum(resgates), sum(portabilidade_recebida), sum(portabilidade_cedida)
        ) as menor_fluxo
    from {{ ref('fct_vgbl') }}
    group by 1
),

provisions as (
    select periodo_ref, sum(provisao_beneficios) as provisao
    from {{ ref('fct_provisoes') }}
    where linha = 'VGBL'
    group by 1
),

compared as (
    select
        periodo_ref,
        saldo,
        menor_fluxo,
        provisao,
        (saldo - entrada) / lag(saldo) over (order by periodo_ref) - 1 as rendimento
    from market
    left join provisions using (periodo_ref)
)

select *
from compared
where menor_fluxo <= 0
    or provisao is null
    or abs(provisao - saldo) > 0.01 * saldo
    or rendimento not between -0.03 and 0.02
