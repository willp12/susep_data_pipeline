{# Insurer (entity) code → name and pro forma group. One row per insurer.

   `pro_forma_group` answers "who holds this book today?" and is applied to the
   whole history, so two periods can be compared without a merger showing up as
   growth. SUSEP's own economic group can't do that: it doesn't follow every
   merger (XS2 → Caixa) and leaves large insurers in two residual buckets,
   01225 = INDEPENDENTE and 99999 = OUTROS GRUPOS.

   Precedence: the hand-maintained map (seed grupos_pro_forma), then the
   insurer's most recent economic group unless it is a residual bucket, then
   the insurer's own name.

   Full join, so an insurer that is in the map but still missing from ses_cias
   (registered after the last load of the lookup) keeps a name. #}
{{ config(materialized='table') }}

with cias as (
    -- One row per code even if the lookup ever carries two spellings of a
    -- name: a repeated code here would duplicate premium in the fact.
    select
        trim(Coenti)      as entity_code,
        max(trim(Noenti)) as entity_name
    from {{ source('susep_ses_bronze', 'ses_cias') }}
    where Coenti is not null and trim(Coenti) != ''
    group by 1
),

mapa as (
    select
        trim(entity_code)     as entity_code,
        trim(insurer)         as insurer,
        trim(pro_forma_group) as pro_forma_group
    from {{ ref('grupos_pro_forma') }}
),

grupo_atual as (
    select
        trim(coenti)  as entity_code,
        trim(cogrupo) as economic_group_code,
        trim(nogrupo) as economic_group_name
    from {{ source('susep_ses_bronze', 'ses_grupos_economicos') }}
    where coenti is not null and trim(coenti) != ''
    qualify row_number() over (partition by trim(coenti) order by damesano desc) = 1
),

seguradoras as (
    select
        coalesce(c.entity_code, m.entity_code) as entity_code,
        coalesce(c.entity_name, m.insurer)     as entity_name,
        m.pro_forma_group
    from cias as c
    full outer join mapa as m on m.entity_code = c.entity_code
)

select
    s.entity_code,
    s.entity_name,
    coalesce(
        s.pro_forma_group,
        if(g.economic_group_code in ('01225', '99999'), null, g.economic_group_name),
        s.entity_name
    ) as pro_forma_group
from seguradoras as s
left join grupo_atual as g on g.entity_code = s.entity_code
