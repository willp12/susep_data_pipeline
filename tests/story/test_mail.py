from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from src.deck.spec import Deck
from src.story.edition import SHORT
from src.story.mail import Mail, write_mail
from src.story.pulse import pulse_page
from src.story.storyline import Storyline
from tests.story._data import COVERAGE, PULSE, RESULTS, closing, slide

_FILES = [Path(f"2026-12-28{suffix}") for suffix in (".pdf", ".pptx", ".sql.md")]


@pytest.fixture
def story() -> Storyline:
    story = Storyline(SHORT, COVERAGE, lambda: RESULTS, lambda edition: "Danos parou de subir")
    story.submit(1, slide())
    said = {"edition": "2026-06-20", "said": "Danos parou de subir"}
    story.submit(2, slide(title="Danos subiu {q2[last].var:pp1}", corrects=[said]))
    story.appendix = [pulse_page(PULSE, COVERAGE)]
    return story


def _mail(story: Storyline, files: list[Path] = _FILES) -> tuple[Mail, Deck]:
    deck = story.deck()
    return write_mail(story, deck, date(2026, 12, 28), files), deck


def test_the_subject_is_the_message_of_the_deck(story: Storyline) -> None:
    title = "O **mercado** parou em {q1.total:bi1}"
    assert story.close(closing(title=title, checks=[{"claim": "parou", "test": "q1.var < 0.005"}]))
    mail, _ = _mail(story)
    assert mail.subject == "SUSEP out/26: O mercado parou em R$ 389,2 bi"  # with a plain space


def test_the_text_version_reads_like_the_email(story: Storyline) -> None:
    assert story.close(closing()).accepted
    mail, _ = _mail(story)
    assert (
        mail.text
        == """\
Insights SUSEP · edição curta de 28/12/2026 · dados até out/26

O mercado parou de crescer e o custo do seguro de Danos subiu

−0,2%
Prêmio em 12 meses, a R$ 389,2 bi
O VGBL encolheu e o resto cresceu.

51,5%
Sinistralidade de Danos no 3T26
Um ano antes, o avanço era menor.

R$ 64,1 bi
Prêmio de Automóvel
É a segunda maior linha de Danos e Pessoas.

Também nesta edição
- Página 4 (corrige a edição de 20/06/2026): Danos subiu 8,3 pontos
- Página 5: A linha Crédito está fora do padrão em out/26: sinistralidade de 203,0%, e o normal é \
65,7%

Em anexo
- O deck em PDF (6 páginas), o PowerPoint editável e o SQL de cada query.

Fonte: SUSEP/SES, carga de 15/12/2026; queries 1, 2, 3. Textos escritos por IA a partir de dados \
públicos. A última página do deck diz como os números foram conferidos."""
    )


def test_data_that_may_be_behind_is_said_at_the_top(story: Storyline) -> None:
    assert story.close(closing()).accepted
    story.coverage = replace(COVERAGE, unchecked_since=date(2026, 12, 15))
    mail, _ = _mail(story)
    assert mail.text.splitlines()[:3] == [
        "Insights SUSEP · edição curta de 28/12/2026 · dados até out/26",
        "Dados conferidos com a SUSEP em 15/12/2026: pode haver mais novos.",
        "",
    ]


def test_the_pages_it_names_are_the_ones_of_the_deck(story: Storyline) -> None:
    assert story.close(closing()).accepted
    _, deck = _mail(story)
    assert {n: page.slide.title for n, page in story.asides.items()} == {
        n: deck.slides[n - 1].title for n in (4, 5)
    }


def test_the_html_has_the_same_words_in_colour(story: Storyline) -> None:
    assert story.close(closing()).accepted
    html = _mail(story)[0].html
    assert 'color:#D9481C">51,5%</td>' in html
    assert 'color:#007A99">−0,2%</td>' in html
    assert "a R$\u00a0389,2\u00a0bi</td>" in html  # an amount never breaks in two lines


def test_what_a_model_wrote_brings_no_markup(story: Storyline) -> None:
    blocks = closing()["blocks"]
    blocks[0]["text"] = 'Um **ponto** <img src=x onerror="alert()"> & <script>só</script>.'
    assert story.close(closing(blocks=blocks)).accepted
    html = _mail(story)[0].html
    assert "Um <strong>ponto</strong> &lt;img src=x onerror=&quot;" in html
    assert "& <" not in html and "<script" not in html and "<img" not in html


def test_only_what_is_there_is_announced(story: Storyline) -> None:
    mail, _ = _mail(story, _FILES[1:])  # LibreOffice failed
    assert "- O PowerPoint editável e o SQL de cada query.\n" in mail.text


def test_a_deck_without_a_summary_lists_its_slides(story: Storyline) -> None:
    mail, _ = _mail(story)
    assert mail.subject == "SUSEP out/26: O que esta edição mostra"
    assert "\np. 3\nA sinistralidade de Danos subiu 8,3 pontos" in mail.text


def test_an_edition_with_nothing_else_doesnt_say_so() -> None:
    story = Storyline(SHORT, COVERAGE, lambda: RESULTS)
    for position in (1, 2):
        assert story.submit(position, slide()).accepted
    assert "Também nesta edição" not in _mail(story)[0].text
