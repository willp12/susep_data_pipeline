{# What the rates of the report mean, in one place. Every mart takes them from
   here, so the same name can't stand for two numbers.

   They are ratios of sums: use them after adding the columns up, never average
   them. `suffix` picks another version of the columns, such as '_ano_antes'. #}

{# NULL where the base isn't positive: reversals can leave a small insurer with
   negative premium in a month, and a ratio over that has no meaning. #}
{% macro rate(part, base) -%}
    if({{ base }} > 0, {{ part }} / {{ base }}, null)
{%- endmacro %}

{# The premium that commission is paid on. SUSEP splits premium into two
   accounting regimes (quadro 2) but reports a single commercial expense for
   both (quadro 8), and the capitalisation regime (VGBL, life with savings) has
   no earned premium. Its written premium counts instead. #}
{% macro commission_base(suffix='') -%}
    (coalesce(premio_ganho{{ suffix }}, 0) + coalesce(premio_emitido_cap{{ suffix }}, 0))
{%- endmacro %}

{% macro commission(suffix='') -%}
    {{ rate('desp_com' ~ suffix, commission_base(suffix)) }}
{%- endmacro %}

{# Claims and earned premium are of the risk regime alone. Where it is less than
   1% of the premium there is no loss ratio to speak of: a few stray entries
   would pass for the one of VGBL. #}
{% macro has_risk_premium(suffix='') -%}
    premio_ganho{{ suffix }} > greatest(0, {{ commission_base(suffix) }} / 100)
{%- endmacro %}

{% macro loss_ratio(suffix='') -%}
    if({{ has_risk_premium(suffix) }}, sinistro_ocorrido{{ suffix }} / premio_ganho{{ suffix }}, null)
{%- endmacro %}

{# What is left with the insurer, on both sides, after reinsurance. #}
{% macro net_loss_ratio(suffix='') -%}
    if(
        {{ has_risk_premium(suffix) }} and premio_ganho{{ suffix }} > despesa_resseguros{{ suffix }},
        (sinistro_ocorrido{{ suffix }} - receita_resseguro{{ suffix }})
        / (premio_ganho{{ suffix }} - despesa_resseguros{{ suffix }}),
        null
    )
{%- endmacro %}

{# Written premium against that of a year before: 0.05 is a rise of 5%. #}
{% macro growth() -%}
    {{ rate('premio_emitido', 'premio_emitido_ano_antes') }} - 1
{%- endmacro %}
