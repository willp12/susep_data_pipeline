"""A made-up deck that goes through every kind of slide and chart."""

from __future__ import annotations

from src.deck.spec import (
    BarChart,
    Block,
    Bubble,
    BubbleChart,
    Callout,
    Cell,
    Column,
    ColumnChart,
    ContentSlide,
    CoverSlide,
    Deck,
    Exhibit,
    Fmt,
    HeatMap,
    HeatRow,
    LineChart,
    Marimekko,
    MekkoColumn,
    MekkoPart,
    Panel,
    PanelItem,
    Series,
    SideColumn,
    Step,
    SummarySlide,
    Table,
    Visual,
    Waterfall,
)
from src.deck.theme import Color

QUARTERS = ("1T25", "2T25", "3T25", "4T25", "1T26", "2T26", "3T26")
SOURCE = "Dados fictícios, só para teste. Fonte: SUSEP/SES, carga de 15/12/2026; queries 1, 2"
PANEL = Panel(
    title="O que isso diz",
    items=(
        PanelItem(heading="Não é um mês isolado", text="Três meses seguidos acima de **52%**."),
        PanelItem(heading="Parte é efeito de base", text="Uma reversão de R$ 369 mi em 3T25."),
    ),
)

LINE = LineChart(
    categories=QUARTERS,
    series=(
        Series(name="Bruta", values=(47.8, 49.1, 43.2, 43.8, 44.0, 42.2, 51.5), color=Color.ALERT),
        Series(name="Líquida de resseguro", values=(44.8, 41.8, 43.0, 42.9, 43.5, 41.5, 50.9)),
    ),
    fmt=Fmt(decimals=1, suffix="%"),
    callouts=(Callout(series="Bruta", category="2T25", text="enchentes"),),
)
COLUMNS = ColumnChart(
    categories=QUARTERS,
    series=(Series(name="Prêmio", values=(1336, 1305, 1369, 1234, 1293, 1296, 1226)),),
    highlight=("3T26",),
)
STACKED_COLUMNS = ColumnChart(
    categories=QUARTERS,
    series=(
        Series(name="Antes da fusão", values=(500, 480, 120, 0, 0, 0, 0)),
        Series(name="Depois da fusão", values=(0, 0, 390, 470, 465, 440, 430)),
    ),
)
BARS = BarChart(
    categories=("Patrimonial", "Riscos Financeiros", "Automóvel", "Transportes"),
    series=(Series(name="Variação", values=(1185.0, 1018.4, 240.0, -310.2)),),
    fmt=Fmt(signed=True),
    highlight=("Transportes",),
)
STACKED_BARS = BarChart(
    categories=("Patrimonial", "Riscos Financeiros", "Automóvel"),
    series=(
        Series(name="Devolvido", values=(692, 877, 429), color=Color.LIGHT),
        Series(name="Retido", values=(493, 141, 589), color=Color.ALERT),
    ),
    side=SideColumn(title="Devolvido %", values=("**58%**", "**86%**", "**42%**")),
)
WATERFALL = Waterfall(
    steps=(
        Step(name="Danos", value=7.5),
        Step(name="Pessoas", value=5.2),
        Step(name="VGBL", value=-13.4),
    ),
    total="Mercado",
)
MARIMEKKO = Marimekko(
    columns=(
        MekkoColumn(
            name="Automóvel",
            total=64.3,
            parts=(
                MekkoPart(name="Porto", value=17.4),
                MekkoPart(name="HDI/Yelum", value=10.3),
                MekkoPart(name="Allianz", value=9.0),
            ),
        ),
        MekkoColumn(name="Patrimonial", total=37.0, parts=(MekkoPart(name="Porto", value=3.3),)),
        MekkoColumn(name="Outras linhas", total=27.0),
        MekkoColumn(
            name="Rural", total=11.8, highlight=True, parts=(MekkoPart(name="A", value=7.0),)
        ),
        MekkoColumn(
            name="Habitacional", total=8.8, highlight=True, parts=(MekkoPart(name="B", value=4.5),)
        ),
    )
)
HEATMAP = HeatMap(
    columns=QUARTERS,
    rows=(
        HeatRow(
            name="Riscos Financeiros",
            values=(26, 60, 38, 37, 32, 36, 73),
            reference=31,
            extra=("1ª de 7",),
        ),
        HeatRow(
            name="Habitacional",
            values=(24, 24, 25, 22, 26, None, 26),
            reference=24,
            extra=("2ª de 7",),
        ),
    ),
    extra=("Posição",),
)
BUBBLES = BubbleChart(
    points=(
        Bubble(name="Automóvel", x=6.1, y=61.5, size=64.3),
        Bubble(name="Patrimonial", x=6.0, y=29.0, size=37.0),
        Bubble(name="Riscos Financeiros", x=19.8, y=49.0, size=12.3, color=Color.ALERT),
        Bubble(name="Rural", x=-9.1, y=31.0, size=11.8),
        Bubble(name="Habitacional", x=11.4, y=25.0, size=8.8, color=Color.PRIMARY),
        Bubble(name="Responsabilidades", x=0.2, y=31.5, size=4.5),
    ),
    x_average=5.3,
    y_average=46.0,
)
TABLE = Table(
    columns=(
        Column(title="Indicador", width=2),
        Column(title="Hoje", numeric=True),
        Column(title="Variação", numeric=True),
    ),
    rows=(
        ("**Danos**", "149,4", Cell(text="**+5,3%**", color=Color.PRIMARY)),
        ("**VGBL**", "135,3", Cell(text="**−9,0%**", color=Color.ALERT)),
    ),
)
VISUALS: dict[str, Visual] = {
    "line": LINE,
    "columns": COLUMNS,
    "stacked columns": STACKED_COLUMNS,
    "bars": BARS,
    "stacked bars": STACKED_BARS,
    "waterfall": WATERFALL,
    "marimekko": MARIMEKKO,
    "heat map": HEATMAP,
    "bubbles": BUBBLES,
    "table": TABLE,
}


def content(*visuals: Visual, panel: Panel | None = None, title: str = "") -> ContentSlide:
    return ContentSlide(
        tracker="1  Mercado",
        title=title or "Uma mensagem por slide, provada pelo gráfico logo abaixo dela",
        source=SOURCE,
        notes="Query 1: select 1",
        exhibits=tuple(
            Exhibit(title="Título do gráfico", unit="R$ milhões", visual=visual)
            for visual in visuals
        ),
        panel=panel,
    )


def sample_deck() -> Deck:
    wide = (MARIMEKKO, HEATMAP)
    return Deck(
        title="Amostra do motor de slides",
        slides=(
            CoverSlide(
                title="Mercado segurador brasileiro",
                subtitle="Amostra do motor de slides, com dados fictícios",
                bars=(80, 58, 51, 48, 55, 49, 43, 52),
                caption="Barras: indicador fictício, por trimestre",
                notes="Query 1: select 1",
            ),
            SummarySlide(
                tracker="Sumário executivo",
                title="Três números resumem o trimestre, e cada um traz a sua mensagem",
                source=SOURCE,
                blocks=(
                    Block(
                        number="51,5%",
                        heading="Sinistralidade de Danos",
                        text="A maior desde o 2T24.",
                        color=Color.ALERT,
                    ),
                    Block(number="−0,2%", heading="Prêmio parado", text="O VGBL anulou o ganho."),
                    Block(number="R$ 368 bi", heading="Em 12 meses", text="Sem o VGBL, +5,8%."),
                ),
            ),
            *(
                content(visual, panel=None if visual in wide else PANEL)
                for visual in VISUALS.values()
            ),
            content(TABLE, WATERFALL),
        ),
    )
