# susep-ses-pipeline

[![CI](https://github.com/willp12/susep_data_pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/willp12/susep_data_pipeline/actions/workflows/ci.yml)

**Português (BR)** · [English](README.md)

Pipeline de engenharia de dados que ingere estatísticas públicas do
[SUSEP SES](https://www2.susep.gov.br/menuestatistica/SES/principal.aspx) para
BigQuery, usando GCS como storage intermediário e dbt para transformações.

> **Status:** ativo — ingestão e report de insights semanais via GitHub Actions;
> chat analítico local; infra em Terraform.

## Stack

- Python 3.12 (exato)
- [uv](https://docs.astral.sh/uv/) como package manager
- httpx + selectolax (scraping)
- polars (processamento CSV)
- google-cloud-bigquery + google-cloud-storage (single-cloud: GCP only)
- dbt-core / dbt-bigquery (>=1.11,<1.12)
- pydantic v2, structlog
- [Claude Agent SDK](https://docs.anthropic.com/en/api/agent-sdk) (agente de insights + chat)
- Streamlit (UI do chat) · Brevo (e-mail transacional) · Tavily (notícias, opcional)
- Terraform (infra GCP: datasets, buckets, service accounts, IAM, WIF)
- ruff, mypy, pre-commit, pytest

## Arquitetura

O fluxo segue o lifecycle de engenharia de dados — geração → ingestão →
armazenamento → transformação → serving:

```mermaid
flowchart LR
    subgraph GER["Geração"]
        SUSEP["Site SUSEP SES<br/>(zip mensal)"]
    end

    subgraph ING["Ingestão<br/>(semanal: ingest.yml · ou make run)"]
        PIPE["src/main.py<br/>scraper · pré-check ·<br/>downloader · unzip → parquet"]
    end

    subgraph ARM["Armazenamento"]
        S3[("GCS {project}-susep-ses-data<br/>raw zip + parquet")]
        BRZ[("BigQuery bronze<br/>ses_seguros · outras 10 tabelas<br/>do zip · ingestion_log")]
    end

    subgraph TRA["Transformação<br/>(dbt build)"]
        STG[("staging<br/>views tipadas")]
        FCT[("marts<br/>fct_seguros + dims →<br/>fct_indicadores → fct_pulso<br/>fct_uf · fct_solvencia ·<br/>fct_provisoes · fct_vgbl")]
    end

    subgraph SRV["Serving — analytics"]
        RUN["Agente de insights<br/>semanal, GitHub Actions<br/>(WIF + SA read-only)"]
        GCS[("GCS reports bucket<br/>decks · reports · queries ·<br/>logs · manifest.json")]
        MAIL["E-mail<br/>(Brevo API)"]
        CHAT["Chat analítico<br/>local, multi-turn<br/>(make chat)"]
    end

    LLM["Provider LLM (AGENT_PROVIDER):<br/>Anthropic API ou LM Studio local"]

    SUSEP --> PIPE
    PIPE --> S3
    S3 -->|"src/loaders (load_table_from_uri)"| BRZ
    BRZ --> STG
    STG --> FCT

    FCT -->|"tools read-only<br/>run_sql ≤ 1 GiB"| RUN
    FCT -->|"tools read-only"| CHAT
    RUN -->|"deck + texto + SQL + log"| GCS
    RUN --> MAIL
    GCS -.->|"manifest<br/>(memória)"| RUN
    GCS -.->|"memória + read_report"| CHAT

    PIPE -.->|"marts novos<br/>pedem o report"| RUN
    PIPE -.->|"falha, aviso<br/>ou mês novo"| MAIL

    LLM -.- RUN
    LLM -.- CHAT
```

Pontos de desenho:

- **Os marts são o contrato**: cada métrica é definida uma vez, no dbt, e o
  agente, o revisor e o chat a leem pronta em `fct_indicadores`. Por trás está o
  fato curado, `fct_seguros` (dedup embutido, nomes oficiais via dims).
- **Um zip, onze tabelas**: a `ses_seguros` guarda todas as cargas, e as outras
  dez têm só o zip mais novo. Cada uma dessas tem uma label com o zip de onde
  veio, e o run carrega as que estão atrasadas (`src/bronze/unzip_tables.py`).
  Assim, uma tabela que entra na pipeline recebe os dados no run seguinte, sem
  esperar a SUSEP publicar, e um arquivo com problema não segura os outros.
- **Arquivo ruim não entra**: a SUSEP reescreve o histórico inteiro a cada zip,
  então um arquivo cortado mudaria trinta anos de números. Antes de guardar um
  novo, `src/ingestion/guard.py` o compara com a última carga, mês a mês: nenhum
  mês pode sumir, nem mudar mais de 5% em linhas ou 10% em algum valor, e o mês
  novo tem de se parecer com o anterior. Em 25 cargas reais, nenhum mês mudou
  mais de 1,1% em linhas ou 3,6% em algum valor. Os outros dez arquivos são
  recusados com menos de 95% das linhas da tabela. A recusa deixa as tabelas como
  estavam e faz o run falhar. Se a SUSEP de fato refez os dados, rode a ingestão
  com `--accept-changes`. Depois da carga, o `dbt` confere se nenhuma chave se
  repete, e avisa de código recente sem nome e de seguradora grande que falta no
  mês mais novo.
- **Uma falha se conserta, ou avisa**: o site da SUSEP fica fora do ar por horas
  ou dias, então a página e o download são tentados de novo por um tempo, e o run
  inteiro, três vezes por semana. Cada run olha o que falta no bucket, nas tabelas
  e nos marts, e não o que o anterior fez; assim, termina o que um que falhou
  deixou pela metade (`src/main.py`). Falha, aviso do `dbt` e mês novo chegam por
  e-mail. O report também não esconde: a capa e o e-mail dizem quando a SUSEP pode
  ter dados mais novos, e ele não sai se um build que falhou deixou os marts com
  partes de duas cargas.
- **O bucket GCS é a fonte de verdade dos reports** — nada de report no git; o
  `manifest.json` (títulos, perguntas em aberto, correções) dá memória barata aos
  runs.
- **Mesmo núcleo, dois modos**: o agente semanal (one-shot) e o chat
  (multi-turn) compartilham tools, gate, glossário, histórico e o toggle de
  provider — Claude API ou LM Studio local.

## Exemplo de output

Um relatório real gerado pelo agente sobre os dados públicos da SUSEP, com a
análise separada do SQL que a sustenta:

- 📄 **[Relatório de insights](docs/example-report.md)** — a análise em markdown
- 🔎 **[Apêndice de queries](docs/example-queries.sql.md)** — o SQL por trás de cada número (citado por `query_no`)

Trecho do sumário executivo (modo _novo ângulo_):

> A previdência privada (PGBL/VGBL) reportada no campo `premio_emitido_cap` do
> SES movimentou R$ 194 bi em 2024 — volume equivalente a **todo o mercado de
> seguros convencional** — e contraiu -18,7% em 2025, com a queda concentrada
> no segundo semestre.

Este exemplo é de antes do deck de slides: hoje a mesma análise sai em
PowerPoint editável, PDF e uma versão em texto, com o SQL ainda separado.

## Setup local

### Pré-requisitos

1. **Python 3.12** — o `uv` cuida de instalar caso não esteja presente.
2. **uv** — instalar conforme [docs oficiais](https://docs.astral.sh/uv/).
3. **Google Cloud SDK** — `gcloud --version` deve responder.

### Instalação

```bash
# Clone e entra no diretório
git clone https://github.com/willp12/susep_data_pipeline.git
cd susep_data_pipeline

# Sincroniza dependências (cria .venv automaticamente) e instala pre-commit
make install

# Ou manualmente:
uv sync --all-groups
uv run pre-commit install
```

### Validação do ambiente

Após `uv sync`, rode:

```bash
uv run python -c "import dbt.version; print(dbt.version.__version__)"
uv run python -c "import polars; print(polars.__version__)"
```

Ambos devem rodar sem erro. Se houver conflito de `pyarrow`/`protobuf` entre
polars e dbt-bigquery, abra uma issue.

## Primeira execução (infra)

A infra é **Terraform** (`infra/`) — datasets, buckets, service accounts, IAM e
WIF. Ver [`infra/README.md`](infra/README.md):

```bash
bash infra/scripts/create-state-bucket.sh   # uma vez (bucket de state)
cd infra && terraform init && terraform apply
```

Um **bootstrap residual** cobre só o que o Terraform não gerencia (preflight,
habilitar APIs, e a tabela `ingestion_log` — cujo schema evolui com o código):

1. `gcloud auth application-default login` + `.env` com `GCP_PROJECT_ID`.
2. `make bootstrap` (ou `bash scripts/bootstrap/run_all.sh`).

| Script                    | O que faz                                                              |
| ------------------------- | ---------------------------------------------------------------------- |
| `00_preflight.sh`         | Valida GCP creds, `.env`, CLIs, e pede confirmação interativa.        |
| `02_gcp_apis.sh`          | Habilita `bigquery.googleapis.com`, `storage.googleapis.com` e `iamcredentials.googleapis.com`. |
| `03_gcp_bigquery.sh`      | Garante os datasets (idempotente, redundante com o Terraform por segurança) e a tabela `ingestion_log` (particionada por `ingestion_date`, clusterizada por `file_name`; converge colunas nullable novas como `period`/`generated_at`). **Nunca faz DELETE/DROP.** |
| `run_all.sh`              | Roda `00 → 02 → 03`, para no primeiro erro.                            |

Os buckets de reports/dados, as SAs (`bq-agent-readonly`, `susep-ingest`) + IAM
e o WIF migraram pro Terraform (antigos `04`/`05` removidos). Para rodar
não-interativamente, setar `BOOTSTRAP_ASSUME_YES=1`.

## Desenvolvimento

| Comando           | Descrição                                                  |
| ----------------- | ---------------------------------------------------------- |
| `make install`    | Sincroniza dependências e instala hooks de pre-commit      |
| `make lint`       | ruff check + ruff format --check + mypy                    |
| `make fmt`        | Autoformata (ruff format + ruff --fix)                     |
| `make test`       | Roda pytest                                                |
| `make run`        | Executa a pipeline (`python -m src.main`)                  |
| `make dbt-build`  | Roda `dbt build` no projeto `dbt/`                         |
| `make bootstrap`  | Executa scripts de provisionamento de infra                |

## Agente de insights

Um agente (Claude Agent SDK) que lê as tabelas do BigQuery e escreve um deck de
insights de negócio, em **PowerPoint editável e PDF**. Os artefatos vão pro
**bucket GCS de reports** e o deck chega por **e-mail** pra revisão humana. Roda
às segundas via GitHub Actions (Claude Opus 5.6); nada é commitado no repo.

A SUSEP publica cerca de uma vez por mês, então há duas edições:

| Edição | Quando | Conteúdo |
| --- | --- | --- |
| **completa** | assim que um mês novo é carregado | 5 a 9 slides: o mercado, a história do período, os grupos, o que observar |
| **curta** | às segundas, se a semana não tem outra edição | 2 ou 3 slides que respondem a uma pergunta que o último deck deixou em aberto |

### Como funciona

- **Fonte preferida:** `susep_ses_marts.fct_indicadores`, com prêmio,
  crescimento, participação, posição, sinistralidade (bruta e líquida de
  resseguro) e comissão do mercado e de cada segmento, linha, ramo e grupo, em
  janelas de 1, 3 e 12 meses, ao lado da mesma janela um ano antes. O que cada
  taxa significa está escrito uma vez só, em `dbt/macros/metrics.sql`. Cada
  recorte e cada janela contém o mercado inteiro, então o `run_sql` recusa a query
  que não diz qual quer. Para o resto, como uma seguradora ou outra janela, o
  agente desce para a `fct_seguros`, o fato curado (dedup do snapshot mais recente
  embutido, particionado por mês), e para staging/bronze.
- **Nomes determinísticos:** a fct traz `branch_name`, `ramo_group_name`,
  `entity_name` e `economic_group_name` (joins das `dim_*`), pra o agente não
  inferir rótulos. As dims vêm das tabelas de domínio do SES.
- **Além de prêmio e sinistro**, quatro marts vindos de outros arquivos do zip:
  - `fct_uf`: prêmio e sinistro por estado;
  - `fct_solvencia`: o capital de cada seguradora diante do mínimo regulatório
    (Resolução CNSP 432/2021);
  - `fct_provisoes`: provisões técnicas, e quanto delas cabe ao resseguro;
  - `fct_vgbl`: aportes, resgates, portabilidade e saldo.

  Eles foram conferidos com outra coisa que a SUSEP publica: o prêmio por estado
  soma o do fato, as provisões somam as dos balanços e o saldo do VGBL fecha com
  os fluxos. Testes do `dbt` repetem a primeira e a última conferência em todo
  build.
- **Taxonomia CNSeg:** além do grupo de ramos SUSEP, a fct traz
  `cnseg_segmento` / `cnseg_grupo_1` / `cnseg_grupo_2` (via `dim_cnseg`), um
  de-para curado mantido no seed `dbt/seeds/cnseg_ramos.csv` — corte de mercado
  paralelo ao da SUSEP. Atualize re-exportando a aba `De_Para_Ramos`. A coluna
  `linha` resume tudo em 15 linhas de negócio, pelo nome que as pessoas usam,
  mais "Demais linhas" para o resto.
- **Grupos pro forma:** `pro_forma_group` diz quem tem a carteira de cada
  seguradora hoje e aplica isso a todo o histórico, para uma fusão não virar
  crescimento (o grupo econômico da SUSEP não acompanha todas as fusões, e um
  quarto do prêmio fica nos dois grupos residuais dela). Vem de dois seeds
  mantidos à mão: `dbt/seeds/grupos_pro_forma.csv` (seguradora → grupo) e
  `dbt/seeds/eventos_carteira.csv` (o que mudou, quando e com que evidência,
  exposto em `dim_evento_carteira`). Para registrar uma fusão, edite os dois; os
  testes unitários conferem se eles concordam, e um aviso do `dbt` aponta
  carteira que some sem evento.
- **Prêmio e comissão:** a coluna canônica `premio_emitido` =
  `premio_de_seguros` + `premio_emitido_cap`, o prêmio do regime de
  capitalização (VGBL e vida com reserva). Esse regime paga comissão mas não tem
  prêmio ganho, então a taxa de comissão é `desp_com` sobre `premio_ganho` +
  `premio_emitido_cap`. `premio_emitido2` é o campo cru da SUSEP, mantido só pra
  rastreabilidade.
- **Tools (read-only):** `describe_table`, `sample_rows`, `run_sql` (com dry-run
  obrigatório + cap de ~1 GiB por query), `search_reports` e `read_report`.
- **Pulso do mercado:** `susep_ses_marts.fct_pulso` compara a sinistralidade, a
  comissão e o crescimento de cada linha com o que é normal para ela: a mediana
  das 36 janelas anteriores de 3 meses. Há alerta quando a taxa está a 3 desvios
  robustos ou mais do normal e a diferença vale R$ 200 milhões ou mais; dos
  últimos 36 meses, 11 não tiveram nenhum, e o mais agitado teve quatro. Toda
  edição tem uma página com essa tabela, escrita só por código
  (`src/story/pulse.py`), e o agente parte dos alertas.
- **O agente escreve mensagens, o código escreve números** (`src/story/`): um
  slide chega como mensagem, gráfico e referências a células das queries, como
  `{q4[last].bruta:pct1}`, e o código as preenche com as linhas do resultado. Um
  número digitado à mão é recusado, e também um título que diz "caiu" sobre um
  número que subiu, ou "a maior da série" sem um teste nos dados que prove.
- **Um segundo agente revisa o deck** (`src/agent/reviewer.py`). Ele vê as páginas
  prontas, em imagem e em texto, e o SQL por trás delas, mas não o raciocínio do
  autor. Procura o que o código não enxerga: fusão lida como crescimento, base
  anormal, causa adivinhada, título que diz demais, gráfico congestionado. Pode
  consultar as tabelas para tirar uma dúvida. O autor corrige cada ponto ou
  defende o slide, por até duas rodadas, e o slide que continua recusado não sai.
  Se o conserto de um ponto pequeno piorar um slide, o deck volta para a versão
  que o revisor tinha aceitado. A página de método diz quantos pontos apareceram
  e quantos o autor resolveu.
- **O código desenha os slides** (`src/deck/`): gráficos nativos do PowerPoint,
  editáveis, com todo texto medido antes de ser desenhado. O LibreOffice gera o
  PDF.
- **Todo número tem seu SQL:** as anotações de cada slide trazem as queries por
  trás dele, a última página lista todas, e o apêndice `<stem>.sql.md` é montado
  a partir do log de chamadas `run_sql` (incluindo rejeitadas e falhas), nunca a
  partir do texto do modelo.
- **Glossário:** as descrições de coluna vêm do `dbt docs` (manifest gerado por
  `dbt parse`), a partir dos `_models.yml`. O `persist_docs` também grava essas
  descrições no BigQuery a cada `dbt build`, então o `describe_table` devolve o
  mesmo texto. Refine-os pra melhorar os insights.
- **Janela:** foca nos últimos 3 anos de `periodo_ref`.
- **Guardrails:** gate default-deny (só as tools acima e as que enviam slides),
  `max_turns` e `max_budget_usd` (config; a edição curta tem metade, e o revisor
  tem o seu próprio limite, metade do limite do autor), além do cap de bytes por
  query. Um run cortado pelo budget ainda publica os slides que terminou, se
  bastarem para um deck.

### Memória entre runs (continuidade)

O prompt de cada run traz três coisas sobre o passado, todas lidas dos títulos no
**`manifest.json` do bucket** (1 GET barato por run):

- as **dez últimas edições**, com os títulos e as perguntas que ficaram em
  aberto;
- um **mapa do que cada edição já cobriu**: linhas de negócio, assuntos como
  estados ou solvência, e grupos, começando pelo que está parado há mais tempo.
  Ele evita que o agente chame de novo o que saiu meses atrás;
- **o que já foi dito sobre cada linha em alerta**, para a história avançar.

Duas tools alcançam o resto: `search_reports` acha todos os títulos sobre uma
linha, um grupo ou uma palavra, e `read_report` traz uma edição inteira com o
SQL. `src/agent/topics.py` tem os nomes que ligam um título a uma linha, a um
assunto ou a um grupo.

As edições curtas alternam entre dois **modos**:

- **deep-dive** — aprofunda um fio de uma edição anterior, ou
- **novo ângulo** — investiga algo ainda não coberto.

Repetir um achado com o mesmo enquadramento é proibido; só vale reabordar uma
métrica se houver informação nova (novo mês, recorte, causa).

**Correções.** Edição publicada nunca é reescrita. O que ela errou continua nos
prompts do agente, do revisor e do chat, vindo de duas fontes:

- `src/story/corrections.toml`, escrito à mão. Cada lote sai uma vez, como página
  do deck seguinte.
- o manifest, que registra todo slide que corrige uma edição anterior. O slide
  avisa no topo e cita o achado antigo no rodapé, e o código só aceita palavras
  que foram mesmo publicadas.

Cada tema corrigido vira também um teste. Um teste do `dbt` guarda o número certo e
avisa, em toda carga, se ele mudar. E [evals/report](evals/report/README.md) põe os
mesmos erros, já em slides, na frente do revisor, e refaz ao autor as perguntas que
as edições antigas responderam mal. Essa parte chama os modelos, então roda à mão,
antes de trocar de modelo ou de prompt.

Um report publicado fica visível pro run seguinte imediatamente, sem esperar
merge de PR. Reports antigos do repo entram no bucket via backfill one-off:

```bash
uv run python scripts/backfill_reports_to_gcs.py   # idempotente
```

### Entrega por e-mail

Depois de publicar no GCS, o run envia a edição por e-mail via a API
transacional do [Brevo](https://www.brevo.com). O e-mail (`src/story/mail.py`) é
o sumário executivo do deck: a mensagem principal no assunto e três números, cada
um com a sua mensagem, já testados e revisados como página 2. Abaixo vêm o alerta
do pulso, as correções, se houver, e o que está em anexo: o PDF, o PowerPoint e o
SQL. Ele se ajusta ao celular e ao Outlook, que desenha e-mails com o Word.

Configuração via env — `BREVO_API_KEY` (Brevo > SMTP & API > API keys),
`REPORT_EMAIL_FROM` (remetente **verificado** no Brevo, em Senders & IPs) e
`REPORT_EMAIL_TO` (aceita lista separada por vírgula). Se faltar qualquer um, o
envio é **pulado** com warning; o envio é best-effort e nunca falha o run (o
report já está publicado).

### Rodar localmente

```bash
# Pré-requisitos: ANTHROPIC_API_KEY (ou CLAUDE_CODE_OAUTH_TOKEN, ver abaixo)
# no .env e o bucket de reports criado. O CLI do Claude Code vem com o SDK.
# O LibreOffice só é necessário para o PDF; sem ele o deck sai do mesmo jeito.
uv run dbt parse --project-dir dbt --profiles-dir dbt   # gera o glossário
uv run python -m src.agent.main --dry-run   # só escreve em reports/dry-run/, inclusive o e-mail
uv run python -m src.agent.main             # publica no GCS e envia o e-mail
uv run python -m src.agent.main --edition completa   # em vez da que cabe hoje
```

Cada edição deixa estes arquivos no bucket, todos com o nome da data
(`2026-12-28`, e `_2`, `_3`… para reruns no mesmo dia):

```
decks/<ano>/<stem>.pptx · .pdf · .json   # o deck, e os dados e testes dele
reports/<ano>/<stem>.md                  # versão em texto, lida pelos próximos runs e pelo chat
queries/<ano>/<stem>.sql.md              # o SQL de cada query
logs/<ano>/<stem>.jsonl                  # run log
manifest.json                            # índice: títulos, perguntas em aberto, correções
```

## Chat analítico

Um chat multi-turn (`src/chat/`) pra conversar sobre os reports publicados e
aprofundar temas: o agente tem a mesma memória do semanal, acha o que já saiu
sobre um assunto com `search_reports`, puxa reports inteiros via `read_report`
(com o SQL do apêndice) e roda queries novas no BigQuery — mesmas tools, mesmo
gate default-deny e mesmo toggle de provider (Anthropic ou LM Studio local).

```bash
make chat-ui     # interface web (Streamlit, http://localhost:8501)
make chat        # ou o REPL no terminal: uv run python -m src.chat.cli
```

Na UI: sidebar com os reports publicados (datas + títulos do manifest, botão
**Explorar** pra puxar um report pra conversa), respostas com as tool calls
visíveis (`read_report`, `run_sql`…), custo da sessão (provider anthropic) e
**Nova conversa** pra zerar o contexto. A conversa vive numa `ChatSession`
multi-turn por aba do navegador (ponte sync/async em `src/chat/bridge.py`).

Comandos no REPL: `/reports` (temas já cobertos), `/custo`, `/sair`.
Guardrails: `CHAT_MAX_TURNS` por pergunta e `CHAT_MAX_BUDGET_USD` pra conversa
inteira (só no provider anthropic; local é grátis). Pré-requisitos: bucket
populado + credenciais GCP; `dbt parse` enriquece o glossário (opcional).

**Notícias da web (opcional):** com `TAVILY_API_KEY` no `.env` (free tier em
<https://tavily.com>), o chat ganha a tool `search_news` — notícias recentes
sobre seguradoras (parcerias, M&A, regulação) como **contexto** dos números,
sempre citadas com fonte + data + link, nunca como fonte de cifras. Cap de
`NEWS_MAX_SEARCHES` buscas por conversa (default 5). Sem a key, a tool não é
registrada e nada muda. (Habilitar no report semanal vem num próximo PR.)

### Rodar com modelo local (LM Studio)

O LM Studio (>= 0.4.1) expõe um endpoint **Anthropic-compatible** (`/v1/messages`),
então o mesmo Agent SDK funciona apontado pra ele — sem API key da Anthropic:

1. No LM Studio: carregar o modelo com **contexto >= 25k tokens** (o SDK é
   pesado em contexto) e ligar o servidor local (aba Developer, porta 1234).
2. No `.env`:

   ```
   AGENT_PROVIDER=local
   AGENT_MODEL=google/gemma-3-27b      # id do modelo no LM Studio
   LMSTUDIO_BASE_URL=http://localhost:1234
   ```

3. `uv run python -m src.agent.main` — publica no GCS e envia e-mail normalmente
   (o cap de budget USD não se aplica; `AGENT_MAX_TURNS` continua valendo).

> **Caveat:** o agente depende de *tool calling* confiável (muitas chamadas de
> `run_sql`). O Gemma é fraco nisso; se ele não emitir tool calls direito,
> modelos como **Qwen3** (14B / 30B-A3B) têm function calling nativo bem melhor
> no LM Studio. O caminho Anthropic segue sendo o default do workflow semanal —
> o modo local é manual/experimental.

### Em produção (GitHub Actions)

- **`insights.yml`** — `schedule` **semanal** (segundas 14:47 UTC, ~2h depois
  do ingest) + `workflow_dispatch`, onde dá para pedir uma edição. Roda com
  `AGENT_MODEL=claude-opus-5-6`, `AGENT_EFFORT=high` e budget de até US$ 3,00
  por deck completo, mais US$ 1,50 para a revisão, e metade disso na edição curta
  (o default local segue sonnet/1,50). O modelo é fixado pelo ID completo, e o CLI do Claude Code pelo
  `uv.lock`, porque vem dentro do pacote do Agent SDK. Autentica no GCP
  via Workload Identity Federation (SA `bq-agent-readonly`: leitura no BQ +
  `objectAdmin` no bucket de reports), roda o agente, **publica no GCS** e envia
  o e-mail. Nada é commitado no repo; as cópias scratch viram artifact do
  workflow (7 dias) como rede de segurança. Um run por vez (`concurrency`): o
  manifest do bucket diz qual edição cabe, e o run que encontra a edição da semana
  já publicada para ali.
- **`ingest.yml`** — `schedule` às **segundas, terças e quintas** (12:17 UTC; o
  GitHub costuma começar horas depois) + `workflow_dispatch`. A SUSEP refaz o
  arquivo às segundas, e os outros dois dias existem para quando o site dela está
  fora do ar. Também autentica no GCP via Workload Identity Federation, com a SA de
  escrita `susep-ingest`, que nenhum outro workflow pode usar. Roda `python -m src.main`
  (scrape → pré-check barato → ingere só se mudou → `dbt build`). Sem arquivo
  novo, o `dbt build` ainda roda se o projeto dbt mudou desde o último, então um
  modelo ou seed mergeado chega aos marts em poucos dias. Manda por e-mail o que
  precisa de uma pessoa (veja *Uma falha se conserta*, acima), e nada num run
  comum. Sempre que os marts são refeitos, dispara o `insights.yml`, que decide se
  cabe uma edição. Um ingest por vez (`concurrency`), pois escreve no GCS/BQ e
  reconstrói os marts. O disparo manual tem a opção `accept_changes`, para um
  arquivo que foi recusado e está certo.
- **`ci.yml`** — em push/PR: ruff + mypy + pytest + scan de segredos (gitleaks).
- **Secrets/vars necessários:** secrets `ANTHROPIC_API_KEY` (ou
  `CLAUDE_CODE_OAUTH_TOKEN` — cobra na assinatura, ver abaixo),
  `GCP_WIF_PROVIDER` (os dois workflows), `GCP_AGENT_SA` (insights, read-only),
  `BREVO_API_KEY`, `REPORT_EMAIL_FROM`, `REPORT_EMAIL_TO`; variável
  `GCP_PROJECT_ID`. Não há chave de conta de serviço.
- **Cobrança por assinatura (opcional):** `claude setup-token` (plano Pro/Max)
  gera um token OAuth de ~1 ano; salvo como secret `CLAUDE_CODE_OAUTH_TOKEN`,
  ele **vence** a API key e os runs do agente passam a consumir a cota da
  assinatura (compartilhada com o uso interativo do Claude Code) em vez de
  créditos de API. Para voltar pra API, basta deletar o secret. O
  `AGENT_MAX_BUDGET_USD` segue valendo como guardrail (custo vira estimativa).

### Git workflow

- Trabalho em feature branches (`feat/`, `fix/`, `chore/`) que entram em `main`
  via PR; cada PR roda o CI (ruff + mypy + pytest + scan de segredos).
- [Conventional Commits](https://www.conventionalcommits.org/).

## Estrutura

```
susep-ses-pipeline/
├── .github/workflows/            # ci.yml (lint/test/secret-scan) · ingest.yml · insights.yml
├── infra/                        # Terraform (datasets, buckets, SAs, IAM, WIF)
├── scripts/
│   ├── bootstrap/                # provisionamento residual (APIs + ingestion_log)
│   ├── backfill_reports_to_gcs.py
│   └── deck_font_widths.py       # regenera as larguras com que o motor de slides mede texto
├── src/
│   ├── main.py                   # entrypoint da pipeline de ingestão
│   ├── config.py                 # carrega env vars
│   ├── ingestion/                # scraper, hasher, downloader
│   ├── bronze/                   # unzip → parquet
│   ├── storage/                  # GCS object I/O (upload/download/parse gs://)
│   ├── loaders/                  # GCS → BigQuery (load_table_from_uri)
│   ├── state/                    # ingestion_log, versão dos marts
│   ├── agent/                    # agente de insights (tools, glossário, histórico, prompt)
│   ├── story/                    # slides que o agente envia: referências, testes, correções
│   ├── deck/                     # motor de slides: spec do deck → .pptx editável → PDF
│   └── chat/                     # chat analítico multi-turn (CLI + Streamlit)
├── dbt/
│   ├── models/                   # staging (views tipadas) + marts (fatos, indicadores, pulso + dims)
│   ├── seeds/                    # de-para de ramos CNSeg, grupos pro forma, eventos de carteira
│   └── macros/                   # definições das métricas, br_to_numeric, generate_schema_name
├── reports/                      # scratch local do run (fonte de verdade = bucket GCS)
├── evals/                        # avaliações dos agentes, à mão e fora do CI (precisao, report)
├── tests/                        # espelha src/ (pytest + fakes; sem rede/creds)
└── pyproject.toml
```

## Orchestration (self-hosted Airflow)

The weekly run also exists as the **`susep_weekly`** DAG on the self-hosted
[Airflow platform](https://github.com/willp12/airflow) (GCP Spot VM,
DockerOperator) — see that repo's `docs/integration-guide.md` for the
integration contract.

- **Deploy** — `.github/workflows/deploy.yml`: on every push to `main` it
  builds the task image from this repo's `Dockerfile` (pushed to Artifact
  Registry as `pipelines/susep_data_pipeline:latest` + `:git-sha`) and rsyncs
  `dags/` to the platform's DAGs bucket (`dags/susep_data_pipeline/`). It
  authenticates with the platform's WIF pair — repo *variables*
  `GCP_AIRFLOW_WIF_PROVIDER` / `GCP_AIRFLOW_DEPLOYER_SA` — distinct from the
  `GCP_WIF_PROVIDER`/`GCP_AGENT_SA` *secrets* that belong to `insights.yml`.
- **DAG** — `dags/susep.py`: `run_pipeline >> insights_gate >> run_insights`,
  both tasks on the same image (`uv run python -m src.main`; then `dbt parse`
  + `python -m src.agent.main`). The explicit dependency replaces the 2-hour gap
  between the two GitHub Actions crons: the agent runs iff the ingest succeeded.
- **Parallel-run status** — the GitHub Actions crons (`ingest.yml`,
  `insights.yml`) remain the production schedulers for now. The DAG runs
  Mondays **15:00 UTC**, ~3 h after the time of the GH ingest; whichever comes
  second no-ops cheaply on the unchanged SUSEP hash. The insights task
  defaults **off** (`params.insights=false`) so the weekly report and e-mail
  aren't duplicated — manual validation runs pass `{"insights": true}`. At
  cutover: remove `schedule:` from both workflows (keep `workflow_dispatch`
  as a fallback), give the DAG the cron of `ingest.yml` and flip the insights
  default to `true`.
- **Secrets** — resolved at runtime from GCP Secret Manager through the
  Airflow secrets backend (`{{ var.value.anthropic_api_key }}`,
  `claude_code_oauth_token`, `brevo_api_key`); nothing in DAG code or baked
  into the image. The report e-mail addresses resolve the same way
  (`report_email_to` / `report_email_from`, empty fallback — the e-mail
  steps log+skip while unset): not secrets, but operator PII kept out of
  the repo.
- **Single-SA trade-off** — CI keeps the least-privilege split (insights runs
  as the read-only `bq-agent-readonly`, ingest as `susep-ingest`, both via WIF).
  On Airflow, both tasks run as the VM's single SA (`airflow-vm@`, ADC from
  the metadata server, no key files; data-side grants live in `infra/`), so
  the insights task technically holds write access it doesn't need. Accepted
  for a solo-maintained platform; the documented hardening path is per-task
  service accounts via SA impersonation inside the containers.

## Fora de escopo (por ora)

- Demais CSVs de fato do zip (resseguros, capitalização, previdência…); as
  tabelas de domínio/lookup já são ingeridas.
- Camadas silver/gold no dbt e separação dev vs prod.
- Alertas de Slack.

## Licença

[MIT](LICENSE).
