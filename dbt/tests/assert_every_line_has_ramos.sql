{# The lines of business in dim_cnseg are matched by the names CNSeg uses, which
   live in a hand-maintained seed. A name spelled differently there would send a
   whole line to "Demais linhas" without any error, so count them. #}

select count(distinct linha) as lines_found
from {{ ref('dim_cnseg') }}
having lines_found != 16
