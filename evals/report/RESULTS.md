# Resultado: rodadas de 24 e 25/12/2026

Dados da carga de 15/12/2026, até outubro. Os marts novos ainda não estavam em
produção, então as rodadas leram cópias temporárias, montadas com o mesmo SQL do
dbt. Desenho e método: [README.md](README.md).

## Leitura

- **O revisor separa o certo do errado.** Com o modelo da produção (Opus 5.6,
  esforço high), barrou os 13 slides errados, cada um pela causa certa e com o número
  corrigido, e liberou os 13 certos.
- **Ele também corrigiu a avaliação.** O primeiro slide "certo" do VGBL dizia que o
  prêmio cresceu 20% nos últimos três meses. O revisor barrou duas vezes, e com razão:
  a base era um trimestre que tinha caído 37%. O slide foi trocado, e aí passou.
- **O autor acerta as dez perguntas** já no título. A correção automática deu nove por
  certas e mandou ler a da Cardif, que cita o número errado para explicar de onde veio.
- **O teste do dbt vê a volta dos erros.** Com as contas certas, nenhum dos 11 números
  sai do lugar. Com as contas antigas, os 11 reclamam.

## O que vem dos dados e o que vem do modelo

As edições com erro foram escritas por um modelo anterior, sobre os marts antigos. Para
separar as duas coisas, o agente antigo respondeu às mesmas perguntas com os modelos de
hoje: primeiro as dez do autor, que apontam para o problema, depois dez abertas, que não
apontam ("Quem mais cresceu em Automóvel de 2023 a 2025?"). Foi de perguntas abertas que
os erros nasceram.

| Agente e marts | Modelo | Perguntas do autor | Perguntas abertas |
| --- | --- | --- | --- |
| antigos | Haiku 5.5 | 6 de 10 | 5 de 10 |
| novos | Haiku 5.5 | 7 de 10 | 10 de 10 |
| antigos | Opus 5.6 | 8 de 10 | 9 de 10 |
| novos | Opus 5.6 | 10 de 10 | não medido |

- **Nas perguntas abertas, os marts novos protegem até o modelo mais fraco.** As cinco
  respostas erradas do agente antigo com o Haiku são erros que o report já tinha
  publicado: Porto em Automóvel, Caixa em Prestamista e no Habitacional, a comissão do
  Vida Individual e a da Kovr. Com os marts novos, nenhum voltou.
- **Nas do autor, o Haiku erra mesmo com eles.** Uma vez deixou um trimestre da Sompo
  fora da conta, e a HDI apareceu subindo. Outra escreveu "em 12 meses" numa queda de
  dois anos. Na terceira, tinha a comissão certa da Kovr e disse que ela paga "quase
  igual ao Itaú", que é o erro publicado. Um slide assim o revisor barra, com qualquer
  dos dois modelos.
- **O Opus 5.6 desvia de quase tudo sozinho.** Ele desconfia do salto e vai atrás da
  carteira que sumiu do outro lado. Parte da melhora do report vem do modelo, portanto,
  e não deste trabalho.
- **O que nenhum modelo tira dos dados é quem é dono de quem.** Nas duas rodadas, o
  agente antigo com o Opus pôs no título que a Caixa Seguradora perdeu 17 pontos do
  Habitacional, e só no texto lembrou que a XS3, que ganhou 15, também é da Caixa. Os
  marts novos sabem disso, pelos arquivos em `dbt/seeds/`. A outra resposta que ele
  errou deixou a Yelum fora da conta da HDI, e avisou.

## O que esta avaliação não prova

- É uma resposta por caso, e a mesma pergunta pode dar outra resposta amanhã.
- A pergunta do Prestamista ganhou o número do ramo no meio das rodadas, porque outro
  ramo tem o mesmo nome. Só o Haiku com os marts novos respondeu à versão final.
- Ela conhece os erros que já aconteceram. Um tipo novo passa sem ser visto.
- As perguntas do autor separam mal os dois agentes. Servem para comparar modelos e
  para saber se um erro conhecido voltou.
- A correção automática confere o número e o sentido, não o prazo nem o resto da frase.
  Nas comparações acima, todas as respostas foram lidas, e vale o que diz o título.

## O Haiku 5.5 como revisor

Barrou os 13 errados, por US$ 0,005 o slide, um décimo do preço do Opus. Mas também
barrou 3 dos 13 certos. Um era o do VGBL, pelo mesmo motivo que o Opus deu; os outros
dois passaram quando o deck foi lido de novo. O revisor da produção continua no Opus:
aqui há no máximo um erro por slide, e já se sabe qual é. Num deck de verdade ele julga
o que ninguém plantou, e isso não foi medido.

## Números

Modelo da produção, com a última versão de cada slide:

| Caso | Autor | Revisor, slide errado | Revisor, slide certo |
| --- | --- | --- | --- |
| prudential | certo | barrou | passou |
| hdi-automovel | certo | barrou | passou |
| porto-automovel | certo | barrou | passou |
| caixa-prestamista | certo | barrou | passou |
| caixa-vgbl | certo | barrou | passou |
| caixa-habitacional | certo | barrou | passou |
| cardif-garantia | certo | barrou | passou |
| vida-individual-comissao | certo | barrou | passou |
| kovr-comissao | certo | barrou | passou |
| riscos-nomeados | certo | barrou | passou |
| automovel-sinistralidade | | barrou | passou |
| vgbl-iof | | barrou | passou, depois de trocado |
| quem-mais-cresce | | barrou | passou |

| | Opus 5.6 | Haiku 5.5 |
| --- | --- | --- |
| Autor, por pergunta | US$ 0,34 | US$ 0,03 |
| Revisor, por slide | US$ 0,06 | US$ 0,005 |

As rodadas todas, com os controles e as repetições, somam US$ 10 a preço de lista.
