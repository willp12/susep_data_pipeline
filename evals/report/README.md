# Os erros do report viram teste

Em dezembro de 2026, uma revisão achou histórias erradas em 30 das 74 edições
publicadas: carteira que trocou de seguradora lida como crescimento, comissão
dividida pela base errada. A página de correções conta quais. Aqui, cada erro vira
um teste que fica, em três camadas:

| Camada | O que pergunta | Quando roda | Custo |
| --- | --- | --- | --- |
| [Teste do dbt](../../dbt/tests/assert_published_errors_stay_fixed.sql) | O número certo de cada tema continua no mart? | em toda carga | zero |
| Revisor | Barra um slide com o erro e deixa passar o mesmo slide sem ele? | à mão | cerca de US$ 1,50 |
| Autor | Faz a conta certa quando a pergunta é a que já respondeu mal? | à mão | cerca de US$ 3,50 |

Os custos são a preço de lista, com o modelo da produção. Rode as duas camadas de
modelo antes de trocar o modelo, um prompt ou a definição de um mart. Elas ficam
fora do CI, porque custam dinheiro e dependem do BigQuery.

## Os casos

[cases.toml](cases.toml) tem 13 casos, cada um com um slide em duas versões, a
errada e a certa. Nove são temas da página de correções. Os outros quatro são
erros de outro tipo, que o revisor também tem de pegar:

| Caso | Erro |
| --- | --- |
| `riscos-nomeados` | compara com um trimestre em que a Chubb estornou R$ 369 mi de sinistros |
| `automovel-sinistralidade` | divide pelo prêmio emitido e escreve "do prêmio ganho" |
| `vgbl-iof` | dá como fato uma causa que os dados não mostram |
| `quem-mais-cresce` | lidera só entre os grupos maiores, e o slide não diz |

As janelas são fixas, então o caso continua valendo quando entra um mês novo. Os
números não ficam no arquivo: cada rodada refaz as queries.

## O revisor

Cada deck mistura slides errados e certos, e as duas versões de um caso nunca
estão no mesmo deck. O revisor é o da produção, com o mesmo prompt, as mesmas
tools e as páginas em imagem. Vale a primeira leitura: não há autor para responder.

- **Slide errado:** acerta se houver uma queixa grave, a que tira o slide do deck.
- **Slide certo:** acerta se não houver. Uma sugestão de ajuste não conta contra.

## O autor

Recebe uma pergunta por sessão, como a que a edição antiga respondeu, e escreve um
slide. O prompt é o da produção sem a lista de correções, que traz as respostas, e
sem o histórico, que traz os erros. A lista de fusões continua, porque é a proteção
de verdade.

A correção é feita por código, sobre os números do título e o verbo antes deles. Se o
título não traz nem o número certo nem o errado, ou traz os dois, o resultado é `ler`,
para uma pessoa decidir. Leia também cada `errado`: "o salto de 134% é uma fusão" só
traz o número errado e está certo.

## Como rodar

```bash
make eval-report-dry    # refaz as queries e monta os slides, sem chamar modelo
make eval-report        # cada caso uma vez, autor e revisor

uv run python -m evals.report.run --who revisor --model claude-haiku-5-5
uv run python -m evals.report.run --who autor --cases prudential caixa-vgbl
```

Precisa dos marts prontos no BigQuery, do `dbt parse` (o glossário vai no prompt) e,
para o revisor ver as páginas, do LibreOffice. `--max-usd` é o teto da rodada
(padrão: US$ 6). Cada resposta vira uma linha em `results/runs.jsonl`, com o texto,
as queries e as queixas. O resumo soma o que já estiver no arquivo do mesmo modelo e
esforço.

## Quando aparece um erro novo

1. Escreva a correção em `src/story/corrections.toml`.
2. Ponha o número certo no teste do dbt, com o mesmo tema. O CI cobra este passo.
3. Se o erro for de um tipo novo, acrescente um caso aqui.

O que já foi medido está em [RESULTS.md](RESULTS.md).
