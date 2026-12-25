{# CNSeg ramo taxonomy: branch_code → (segmento, grupo_1, grupo_2).

   A curated mapping maintained by CNSeg, distinct from SUSEP's own ramo-group
   classification (dim_grupo_ramo). It rolls the ~180 ramos up into 4 segmentos
   → ~16 grupo_1 → ~40 grupo_2. Source is a checked-in seed (cnseg_ramos), not
   the SUSEP ingestion, since it's a hand-maintained reference table.

   `linha` and `segmento` are ours: the 15 lines of business the reports talk
   about, by the name people use, plus "Demais linhas" for the small ones; and
   the three markets they belong to, where VGBL stands apart because its premium
   is savings and its size hides the rest of life insurance.

   1 row per branch_code (the seed is already deduped to a single mapping per
   code — sub-description variants that share a 4-digit code collapse to the
   same segmento/grupo_1/grupo_2). Static lookup, ~180 rows. #}
{{ config(materialized='table') }}

with ramos as (
    select
        lpad(trim(ramo_code), 4, '0') as branch_code,
        trim(segmento)                as cnseg_segmento,
        trim(grupo_1)                 as cnseg_grupo_1,
        trim(grupo_2)                 as cnseg_grupo_2
    from {{ ref('cnseg_ramos') }}
    where ramo_code is not null and trim(ramo_code) != ''
),

lines as (
    select
        *,
        case
            when cnseg_grupo_2 = 'Família VGBL' then 'VGBL'
            when cnseg_grupo_2 = 'Seguro Coletivo' then 'Pessoas Coletivo'
            when cnseg_grupo_2 = 'Seguro Individual' then 'Pessoas Individual'
            when cnseg_grupo_2 = 'Massificados' then 'Patrimonial massificado'
            when cnseg_grupo_2 = 'Grandes Riscos' then 'Grandes riscos'
            when cnseg_grupo_2 = 'Riscos Diversos' then 'Riscos diversos'
            when cnseg_grupo_2 = 'Fiança Locatícia' then 'Fiança locatícia'
            when cnseg_grupo_2 in ('Crédito', 'Garantia') then cnseg_grupo_2
            when cnseg_grupo_1 = 'Garantia Estendida' then 'Garantia estendida'
            when cnseg_grupo_1 = 'Responsabilidade Civil' then 'Responsabilidade civil'
            when cnseg_grupo_1 in ('Automóvel', 'Habitacional', 'Rural', 'Transportes')
                then cnseg_grupo_1
            else 'Demais linhas'
        end as linha
    from ramos
)

select
    *,
    case
        when linha = 'VGBL' then 'VGBL'
        when linha in ('Pessoas Coletivo', 'Pessoas Individual') then 'Pessoas'
        else 'Danos'
    end as segmento
from lines
