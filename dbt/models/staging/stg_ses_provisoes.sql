{# Technical provisions at the end of each month, typed. The names are SUSEP's. #}

select
    parse_date('%Y%m%d', damesano || '01')     as periodo_ref,
    coenti                                     as entity_code,
    coramo                                     as branch_code,
    {% for provision in [
        'ppng', 'ppngretro', 'ppngrvne', 'pip', 'psl', 'ibnr', 'ibner', 'pda', 'pcp', 'pdr', 'pcc',
        'provbenefconceder', 'provbenefconcedido', 'outras', 'rec_sinliq', 'rec_ibnr', 'rec_ibner'
    ] -%}
    {{ br_to_numeric(provision) }} as {{ provision }}{{ ',' if not loop.last }}
    {% endfor %}
from {{ source('susep_ses_bronze', 'ses_provisoes') }}
