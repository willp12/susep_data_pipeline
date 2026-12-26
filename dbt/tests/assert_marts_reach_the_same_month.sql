{# Warn (don't fail) when a mart doesn't end in the same month as fct_seguros: its
   file of the zip didn't load, or came without the newest month. #}
{{ config(severity='warn') }}

{% set marts = ['fct_uf', 'fct_solvencia', 'fct_provisoes', 'fct_vgbl'] %}

with ends as (
    {% for mart in marts %}
    select '{{ mart }}' as mart, max(periodo_ref) as last_month from {{ ref(mart) }}
    {{ 'union all' if not loop.last }}
    {% endfor %}
),

fact as (
    select max(periodo_ref) as last_month from {{ ref('fct_seguros') }}
)

select e.mart, e.last_month, f.last_month as last_month_of_the_fact
from ends as e
cross join fact as f
where e.last_month is null or e.last_month != f.last_month
