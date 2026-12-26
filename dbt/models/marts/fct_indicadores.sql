{# The report's indicators, ready to read: premium, growth, share, rank, loss
   ratio and commission of the market and of everything it splits into.

   1. One row per cut (`recorte`), window (`janela`) and last month
      (`periodo_ref`). The cut is the level of detail, from the whole market to
      a group in a ramo. The window is the last 1, 3 or 12 months. A query that
      doesn't fix both adds the same premium up more than once.
   2. Every rate is a ratio of two sums over the window, as macros/metrics.sql
      defines it. `_ano_antes` is the same window a year earlier.
   3. Share and rank compare groups inside their market, segment, line or ramo,
      and segments, lines and ramos inside the market. Everyone has a rank, so
      that a "top 10" sorted by it doesn't start with the ones that have none.
   4. A group that stopped writing keeps a row for one more year, with no
      premium, so that its fall shows. One with nothing in either window has no
      row: SUSEP lists zeros for every ramo an insurer may sell.

   It starts in 2014 because SUSEP has reported incurred claims, reinsurance and
   the capitalisation regime only since December 2013. The first windows are
   those that can be compared with a year before. Groups are pro forma. #}

{{ config(
    materialized='table',
    partition_by={'field': 'periodo_ref', 'data_type': 'date', 'granularity': 'month'},
    cluster_by=['recorte', 'janela', 'linha', 'pro_forma_group']
) }}

{% set amounts = [
    'premio_emitido', 'premio_ganho', 'premio_emitido_cap', 'sinistro_ocorrido',
    'desp_com', 'despesa_resseguros', 'receita_resseguro'
] %}

{# What each cut keeps apart; it adds up the rest. #}
{% set ramo = ['segmento', 'linha', 'branch_code', 'branch_name'] %}
{% set all_cuts = {
    'mercado': [],
    'mercado sem VGBL': ['is_vgbl'],
    'segmento': ['segmento'],
    'linha': ['segmento', 'linha'],
    'ramo': ramo,
    'grupo': ['pro_forma_group'],
    'grupo sem VGBL': ['is_vgbl', 'pro_forma_group'],
    'grupo no segmento': ['segmento', 'pro_forma_group'],
    'grupo na linha': ['segmento', 'linha', 'pro_forma_group'],
    'grupo no ramo': ramo + ['pro_forma_group']
} %}
{% set keys = ['is_vgbl'] + ramo + ['pro_forma_group'] %}

{# The unit tests build less than this, to keep what they expect short. #}
{% set first_month = var('indicadores_desde', '2014-01-01') %}
{% set windows = var('indicadores_janelas', [1, 3, 12]) %}
{% set cuts = {} %}
{% for name in var('indicadores_recortes', all_cuts) %}
    {% do cuts.update({name: all_cuts[name]}) %}
{% endfor %}

with monthly as (
    select
        periodo_ref as month,
        linha = 'VGBL' as is_vgbl,
        {{ (ramo + ['pro_forma_group']) | join(', ') }},
        {% for amount in amounts -%}
        sum({{ amount }}) as {{ amount }}{{ ',' if not loop.last }}
        {% endfor %}
    from {{ ref('fct_seguros') }}
    where periodo_ref >= '{{ first_month }}'
    group by month, {{ keys | join(', ') }}
    having {{ amounts | join(' != 0 or ') }} != 0
),

-- Each month counts in every window it belongs to, and again a year later, in
-- the window that one is compared with.
in_windows as (
    select
        * except (month),
        date_add(month, interval lag month) as periodo_ref,
        lag >= 12 as is_year_ago
    from monthly
    cross join unnest({{ windows }}) as janela
    cross join unnest(generate_array(0, 11 + janela)) as lag
    where lag < janela or lag >= 12
),

totals as (
    select
        case
            {%- for name, kept in cuts.items() %}
            when {% for key in keys -%}
                grouping({{ key }}) = {{ 0 if key in kept else 1 }}{{ ' and ' if not loop.last }}
                {%- endfor %} then '{{ name }}'
            {%- endfor %}
        end as recorte,
        janela,
        periodo_ref,
        {{ keys | join(', ') }},
        {% for amount in amounts -%}
        sum(if(is_year_ago, 0, {{ amount }})) as {{ amount }},
        sum(if(is_year_ago, {{ amount }}, 0)) as {{ amount }}_ano_antes{{ ',' if not loop.last }}
        {% endfor %}
    from in_windows
    where periodo_ref <= (select max(month) from monthly)
        and periodo_ref >= date_add(date '{{ first_month }}', interval 11 + janela month)
    group by grouping sets (
        {%- for kept in cuts.values() %}
        ({{ (['janela', 'periodo_ref'] + kept) | join(', ') }}){{ ',' if not loop.last }}
        {%- endfor %}
    )
    -- The other half of the cuts without VGBL is VGBL itself, which is a line.
    having not coalesce(is_vgbl, false)
),

compared as (
    select
        *,
        {% for suffix in ['', '_ano_antes'] -%}
        sum(premio_emitido{{ suffix }}) over peers as total{{ suffix }},
        rank() over (peers order by premio_emitido{{ suffix }} desc) as place{{ suffix }}
        {{- ',' if not loop.last }}
        {% endfor %}
    from totals
    window peers as (
        partition by
            recorte, janela, periodo_ref,
            if(pro_forma_group is null, null, coalesce(branch_code, linha, segmento))
    )
)

select
    recorte,
    janela,
    periodo_ref,
    {{ ramo | join(', ') }},
    pro_forma_group,

    premio_emitido,
    premio_emitido_ano_antes,
    {{ growth() }} as crescimento,
    place as posicao,
    if(premio_emitido_ano_antes > 0, place_ano_antes, null) as posicao_ano_antes,
    {% for suffix in ['', '_ano_antes'] -%}
    {{ rate('premio_emitido' ~ suffix, 'total' ~ suffix) }} as participacao{{ suffix }},
    {{ loss_ratio(suffix) }} as sinistralidade{{ suffix }},
    {{ net_loss_ratio(suffix) }} as sinistralidade_liquida{{ suffix }},
    {{ commission(suffix) }} as comissao{{ suffix }},
    {% endfor %}
    {{ amounts[1:] | join(', ') }}
from compared
