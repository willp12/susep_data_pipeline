{# Warn (don't fail) when a figure that the report once got wrong moves.

   Each line below is a theme of the corrections page
   (src/story/corrections.toml; a pytest test asks for a line per theme), read
   from this mart in a period that is already closed: `certo` is the right
   figure, and `errado` the one that the old error gives, kept here only for
   whoever reads the warning. A returned row is more than 3 points away from
   `certo`. Either the error is back, or the history changed: a merger entered
   eventos_carteira or grupos_pro_forma, or SUSEP restated an old month. If the
   new figure is the right one, write it here. #}
{{ config(severity='warn') }}

with fixados as (
    select *
    from unnest([
        struct(
            'Caixa, VGBL' as tema,
            'grupo na linha' as recorte,
            'VGBL' as linha,
            cast(null as string) as branch_code,
            'Caixa' as pro_forma_group,
            date '2026-10-01' as periodo_ref,
            'crescimento' as medida,
            0.800 as errado,
            -0.006 as certo
        ),
        ('Caixa, Prestamista', 'grupo no ramo', null, '0977', 'Caixa', '2025-12-01', 'crescimento', 0.818, -0.394),
        ('Caixa, Vida em Grupo', 'grupo no ramo', null, '0993', 'Caixa', '2025-12-01', 'crescimento', 0.529, 0.008),
        ('Caixa, Habitacional', 'grupo na linha', 'Habitacional', null, 'Caixa', '2025-12-01', 'participacao', 0.277, 0.498),
        ('Caixa, Vida do Produtor Rural', 'grupo no ramo', null, '1198', 'Caixa', '2023-12-01', 'participacao', 0.000, 0.087),
        ('Prudential', 'grupo', null, null, 'Prudential', '2025-12-01', 'crescimento', 3.415, 0.188),
        ('HDI/Yelum, Automóvel', 'grupo na linha', 'Automóvel', null, 'HDI/Yelum', '2024-12-01', 'crescimento', 1.529, -0.003),
        ('Porto, Automóvel', 'grupo na linha', 'Automóvel', null, 'Porto', '2024-12-01', 'participacao', 0.191, 0.274),
        ('Cardif, Garantia Estendida', 'grupo no ramo', null, '0195', 'Cardif', '2024-12-01', 'crescimento', 1.345, 0.143),
        ('Vida Individual, comissão', 'ramo', null, '1391', null, '2025-12-01', 'comissao', 0.917, 0.167),
        ('Kovr, Prestamista', 'grupo no ramo', null, '0977', 'KOVR', '2026-10-01', 'comissao', 0.110, 0.734)
    ])
),

lidos as (
    select
        f.*,
        case f.medida
            when 'crescimento' then i.crescimento
            when 'participacao' then i.participacao
            when 'comissao' then i.comissao
        end as hoje
    from fixados as f
    left join {{ ref('fct_indicadores') }} as i
        on i.janela = 12
        and i.periodo_ref = f.periodo_ref
        and i.recorte = f.recorte
        and (f.linha is null or i.linha = f.linha)
        and i.branch_code is not distinct from f.branch_code
        and i.pro_forma_group is not distinct from f.pro_forma_group
)

select *
from lidos
where hoje is null or abs(hoje - certo) > 0.03
