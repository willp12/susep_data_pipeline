# susep-ses-pipeline

[![CI](https://github.com/willp12/susep_data_pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/willp12/susep_data_pipeline/actions/workflows/ci.yml)

**English** · [Português (BR)](README.pt-BR.md)

Data-engineering pipeline that ingests public statistics from
[SUSEP SES](https://www2.susep.gov.br/menuestatistica/SES/principal.aspx) —
the statistics system of Brazil's private-insurance regulator — into BigQuery,
using GCS as intermediate storage and dbt for transformations.

> **Status:** active — weekly ingestion and insights report via GitHub Actions;
> local analyst chat; Terraform-managed infra; a self-hosted Airflow DAG runs
> in parallel (see [Orchestration](#orchestration-self-hosted-airflow)).

## Stack

- Python 3.12 (exact)
- [uv](https://docs.astral.sh/uv/) as package manager
- httpx + selectolax (scraping)
- polars (CSV processing)
- google-cloud-bigquery + google-cloud-storage (single-cloud: GCP only)
- dbt-core / dbt-bigquery (>=1.11,<1.12)
- pydantic v2, structlog
- [Claude Agent SDK](https://docs.anthropic.com/en/api/agent-sdk) (insights agent + chat)
- Streamlit (chat UI) · Brevo (transactional e-mail) · Tavily (news, optional)
- Terraform (GCP infra: datasets, buckets, service accounts, IAM, WIF)
- ruff, mypy, pre-commit, pytest

## Architecture

The flow follows the data-engineering lifecycle — generation → ingestion →
storage → transformation → serving:

```mermaid
flowchart LR
    subgraph GER["Generation"]
        SUSEP["SUSEP SES website<br/>(monthly zip)"]
    end

    subgraph ING["Ingestion<br/>(weekly: ingest.yml · or make run)"]
        PIPE["src/main.py<br/>scraper · pre-check ·<br/>downloader · unzip → parquet"]
    end

    subgraph ARM["Storage"]
        S3[("GCS {project}-susep-ses-data<br/>raw zip + parquet")]
        BRZ[("BigQuery bronze<br/>ses_seguros · 10 other tables<br/>of the zip · ingestion_log")]
    end

    subgraph TRA["Transformation<br/>(dbt build)"]
        STG[("staging<br/>typed views")]
        FCT[("marts<br/>fct_seguros + dims →<br/>fct_indicadores → fct_pulso<br/>fct_uf · fct_solvencia ·<br/>fct_provisoes · fct_vgbl")]
    end

    subgraph SRV["Serving — analytics"]
        RUN["Insights agent<br/>weekly, GitHub Actions<br/>(WIF + read-only SA)"]
        GCS[("GCS reports bucket<br/>decks · reports · queries ·<br/>logs · manifest.json")]
        MAIL["E-mail<br/>(Brevo API)"]
        CHAT["Analyst chat<br/>local, multi-turn<br/>(make chat)"]
    end

    LLM["LLM provider (AGENT_PROVIDER):<br/>Anthropic API or local LM Studio"]

    SUSEP --> PIPE
    PIPE --> S3
    S3 -->|"src/loaders (load_table_from_uri)"| BRZ
    BRZ --> STG
    STG --> FCT

    FCT -->|"read-only tools<br/>run_sql ≤ 1 GiB"| RUN
    FCT -->|"read-only tools"| CHAT
    RUN -->|"deck + text + SQL + log"| GCS
    RUN --> MAIL
    GCS -.->|"manifest<br/>(memory)"| RUN
    GCS -.->|"memory + read_report"| CHAT

    PIPE -.->|"new marts<br/>ask for the report"| RUN
    PIPE -.->|"failure, warning<br/>or new month"| MAIL

    LLM -.- RUN
    LLM -.- CHAT
```

Design points:

- **The marts are the contract**: every metric is defined once, in dbt, and the
  agent, its reviewer and the chat read it ready in `fct_indicadores`. Behind it
  is the curated fact table, `fct_seguros` (built-in dedup, official names via
  the dims).
- **One zip, eleven tables**: `ses_seguros` keeps every load, and the other ten
  hold the newest zip only. Each of those has a label with the zip it came from,
  and a run loads the ones that are behind (`src/bronze/unzip_tables.py`). So a
  table added to the pipeline gets its data on the next run, without waiting for
  SUSEP to publish, and one bad file doesn't hold back the rest.
- **A bad file stays out**: SUSEP restates its whole history in every zip, so a
  cut file would rewrite thirty years of figures. Before a new one is stored,
  `src/ingestion/guard.py` compares it with the last load, month by month: no
  month may vanish, nor change by more than 5% in rows or 10% in an amount, and
  a new month has to look like the one before. In 25 real loads no month changed
  by more than 1.1% in rows or 3.6% in an amount. The other ten files are
  refused with under 95% of the rows of their table. A refusal leaves the tables
  as they were and fails the run. If SUSEP did restate its data, run the
  ingestion with `--accept-changes`. After the load, `dbt` checks that no key
  repeats, and warns of recent codes without a name and of large insurers
  missing from the newest month.
- **A failure repairs itself, or tells you**: SUSEP's site goes down for hours or
  days, so the page and the download are tried again for a while, and the whole
  run three times a week. Each run looks at what is missing in the bucket, the
  tables and the marts, not at what the last one did, so it finishes whatever a
  failed one left (`src/main.py`). A failure, a `dbt` warning and a new month are
  e-mailed. The report doesn't hide it either: its cover and e-mail say so when
  SUSEP may have newer data, and it stops if a failed build left the marts with
  parts of two loads.
- **The GCS bucket is the source of truth for reports** — no reports in git;
  `manifest.json` (titles, open questions, corrections) gives runs cheap memory.
- **Same core, two modes**: the weekly agent (one-shot) and the chat
  (multi-turn) share tools, gate, glossary, history and the provider toggle —
  Claude API or local LM Studio.

## Example output

A real report generated by the agent on SUSEP's public data, with the analysis
kept separate from the SQL that backs it (both artifacts are written in
Portuguese, the language of the underlying market):

- 📄 **[Insights report](docs/example-report.md)** — the analysis, in markdown
- 🔎 **[Query appendix](docs/example-queries.sql.md)** — the SQL behind every number (cited by `query_no`)

Excerpt from the executive summary (_new angle_ mode; translated):

> Private pension products (PGBL/VGBL) reported in the SES field
> `premio_emitido_cap` moved R$ 194 bn in 2024 — a volume equivalent to **the
> entire conventional insurance market** — and contracted −18.7% in 2025, with
> the drop concentrated in the second half.

This example predates the slide deck: today the same analysis goes out as an
editable PowerPoint, a PDF and a text version, with the SQL still kept apart.

## Local setup

### Prerequisites

1. **Python 3.12** — `uv` installs it automatically if missing.
2. **uv** — install per the [official docs](https://docs.astral.sh/uv/).
3. **Google Cloud SDK** — `gcloud --version` must respond.

### Installation

```bash
# Clone and enter the directory
git clone https://github.com/willp12/susep_data_pipeline.git
cd susep_data_pipeline

# Sync dependencies (creates .venv automatically) and install pre-commit
make install

# Or manually:
uv sync --all-groups
uv run pre-commit install
```

### Environment check

After `uv sync`, run:

```bash
uv run python -c "import dbt.version; print(dbt.version.__version__)"
uv run python -c "import polars; print(polars.__version__)"
```

Both must run without errors. If there is a `pyarrow`/`protobuf` conflict
between polars and dbt-bigquery, open an issue.

## First run (infra)

The infra is **Terraform** (`infra/`) — datasets, buckets, service accounts,
IAM and WIF. See [`infra/README.md`](infra/README.md):

```bash
bash infra/scripts/create-state-bucket.sh   # once (state bucket)
cd infra && terraform init && terraform apply
```

A **residual bootstrap** covers only what Terraform doesn't manage (preflight,
enabling APIs, and the `ingestion_log` table — whose schema evolves with the
code):

1. `gcloud auth application-default login` + `.env` with `GCP_PROJECT_ID`.
2. `make bootstrap` (or `bash scripts/bootstrap/run_all.sh`).

| Script                    | What it does                                                           |
| ------------------------- | ---------------------------------------------------------------------- |
| `00_preflight.sh`         | Validates GCP creds, `.env`, CLIs, and asks for interactive confirmation. |
| `02_gcp_apis.sh`          | Enables `bigquery.googleapis.com`, `storage.googleapis.com` and `iamcredentials.googleapis.com`. |
| `03_gcp_bigquery.sh`      | Ensures the datasets (idempotent, deliberately redundant with Terraform) and the `ingestion_log` table (partitioned by `ingestion_date`, clustered by `file_name`; converges new nullable columns such as `period`/`generated_at`). **Never does DELETE/DROP.** |
| `run_all.sh`              | Runs `00 → 02 → 03`, stopping at the first error.                      |

The reports/data buckets, the SAs (`bq-agent-readonly`, `susep-ingest`) + IAM
and the WIF setup have moved to Terraform (the old `04`/`05` scripts were
removed). For non-interactive runs, set `BOOTSTRAP_ASSUME_YES=1`.

## Development

| Command           | Description                                                |
| ----------------- | ---------------------------------------------------------- |
| `make install`    | Sync dependencies and install pre-commit hooks             |
| `make lint`       | ruff check + ruff format --check + mypy                    |
| `make fmt`        | Autoformat (ruff format + ruff --fix)                      |
| `make test`       | Run pytest                                                 |
| `make run`        | Run the pipeline (`python -m src.main`)                    |
| `make dbt-build`  | Run `dbt build` on the `dbt/` project                      |
| `make bootstrap`  | Run the infra provisioning scripts                         |

## Insights agent

An agent (Claude Agent SDK) that reads the BigQuery tables and writes a slide
deck of business insights, in **editable PowerPoint and PDF**. The artifacts go
to the **GCS reports bucket** and the deck lands in your **inbox** for human
review. It runs on Mondays on GitHub Actions (Claude Opus 5.6); nothing is
committed to the repo.

SUSEP publishes about once a month, so there are two editions:

| Edition | When | Content |
| --- | --- | --- |
| **completa** (full) | as soon as a new month is loaded | 5 to 9 slides: the market, the story of the period, the groups, what to watch |
| **curta** (short) | on Mondays, if the week has no other edition | 2 or 3 slides that answer one question the last deck left open |

### How it works

- **Preferred source:** `susep_ses_marts.fct_indicadores`, with the premium,
  growth, share, rank, loss ratio (gross and net of reinsurance) and commission
  of the market and of each segment, line, ramo and group, in windows of 1, 3 and
  12 months, next to the same window a year before. What each rate means is
  written once, in `dbt/macros/metrics.sql`. Every cut and window holds the whole
  market, so `run_sql` refuses a query that doesn't say which one it wants. For
  the rest, such as one insurer or another window, the agent goes down to
  `fct_seguros`, the curated fact table (dedup of the latest snapshot built in,
  partitioned by month), and to staging/bronze.
- **Deterministic names:** the fct carries `branch_name`, `ramo_group_name`,
  `entity_name` and `economic_group_name` (joins from the `dim_*` tables), so
  the agent never has to guess labels. The dims come from the SES domain
  tables.
- **Beyond premium and claims**, four marts from other files of the zip:
  - `fct_uf`: premium and claims by state;
  - `fct_solvencia`: the capital of each insurer against the regulatory minimum
    (Resolução CNSP 432/2021);
  - `fct_provisoes`: technical provisions, and what reinsurers owe of them;
  - `fct_vgbl`: contributions, withdrawals, transfers between companies and
    balance.

  They were checked against something else that SUSEP publishes: premium by state
  adds up to the fact table, provisions to the balance sheets, and the balance of
  VGBL to its flows. `dbt` tests repeat the first and the last on every build.
- **CNSeg taxonomy:** besides SUSEP's own grouping of insurance lines, the fct
  carries `cnseg_segmento` / `cnseg_grupo_1` / `cnseg_grupo_2` (via
  `dim_cnseg`), a curated crosswalk maintained in the seed
  `dbt/seeds/cnseg_ramos.csv` — a market cut parallel to SUSEP's. Update it by
  re-exporting the `De_Para_Ramos` sheet. `linha` folds it into 15 lines of
  business by the names people use, plus "Demais linhas" for the rest.
- **Pro forma groups:** `pro_forma_group` says who holds each insurer's book
  today and applies it to the whole history, so a merger isn't read as growth
  (SUSEP's own economic group doesn't follow every merger, and a quarter of the
  premium sits in its two residual buckets). It comes from two hand-maintained
  seeds: `dbt/seeds/grupos_pro_forma.csv` (insurer → group) and
  `dbt/seeds/eventos_carteira.csv` (what moved, when, and the evidence, exposed
  as `dim_evento_carteira`). To record a merger, edit both; unit tests check
  that they agree, and a `dbt` warning points out any book that vanishes
  without an event.
- **Premium and commission:** the canonical column `premio_emitido` =
  `premio_de_seguros` + `premio_emitido_cap`, the premium of the capitalization
  regime (VGBL and life with savings). That regime pays commission but reports
  no earned premium, so the commission rate is `desp_com` over `premio_ganho` +
  `premio_emitido_cap`. `premio_emitido2` is SUSEP's raw field, kept for
  traceability only.
- **Tools (read-only):** `describe_table`, `sample_rows`, `run_sql` (mandatory
  dry-run + ~1 GiB per-query cap), `search_reports` and `read_report`.
- **Market pulse:** `susep_ses_marts.fct_pulso` compares the loss ratio, the
  commission and the growth of each line with what is normal for it: the median
  of the 36 earlier 3-month windows. An alert is a rate 3 robust deviations or
  more from normal, when the difference is worth R$ 200 million or more; in the
  last 36 months, 11 had none and the busiest had four. Every edition has a page
  with this table, written by code alone (`src/story/pulse.py`), and the agent
  starts from the alerts.
- **The agent writes messages, the code writes numbers** (`src/story/`): a slide
  arrives as a message, a chart and references to query cells, such as
  `{q4[last].bruta:pct1}`, and the code fills them in from the rows. A figure
  typed by hand is refused, and so is a title that says "caiu" over a number
  that rose, or "a maior da série" without a test on the data that proves it.
- **A second agent reviews the deck** (`src/agent/reviewer.py`). It sees the
  finished pages, as images and text, and the SQL behind them, but not how the
  author got there. It looks for what code can't catch: a merger read as growth,
  an abnormal base, a guessed cause, a title that says too much, a crowded
  chart. It can query the tables to settle a doubt. The author fixes each point
  or defends the slide, for up to two rounds, and a slide still refused after
  that doesn't go out. If the fix of a small point makes a slide worse, the deck
  goes back to the version the reviewer had accepted. The method page says how
  many points came up and how many the author settled.
- **Slides are drawn by code** (`src/deck/`): native PowerPoint charts, editable
  in place, with every text measured before it is drawn. LibreOffice makes the
  PDF.
- **Every number has its SQL:** each slide's notes carry the queries behind it,
  the last page lists them all, and the appendix `<stem>.sql.md` is assembled
  from the `run_sql` call log (including rejected and failed calls), never from
  the model's text.
- **Glossary:** column descriptions come from `dbt docs` (manifest generated by
  `dbt parse`), sourced from the `_models.yml` files. `persist_docs` also
  writes them into BigQuery on every `dbt build`, so `describe_table` returns
  the same text. Refine them to improve the insights.
- **Window:** focuses on the last 3 years of `periodo_ref`.
- **Guardrails:** default-deny gate (only the tools above and the ones that send
  slides), `max_turns` and `max_budget_usd` (config; a short edition gets half,
  and the reviewer has its own cap, half of the author's), plus the per-query
  byte cap. A run cut by the budget still publishes the slides it finished, if
  they are enough for a deck.

### Cross-run memory (continuity)

The prompt of every run has three things about the past, all read from the
titles in the **bucket's `manifest.json`** (one cheap GET per run):

- the **latest ten editions**, with their titles and the questions they left
  open;
- a **map of what every edition covered**: lines of business, subjects such as
  states or solvency, and groups, starting with what was left alone for longest.
  It keeps the agent from calling new what came out months ago;
- **what was already said on each line in alert**, so that the story moves on.

Two tools reach the rest: `search_reports` finds every title on a line, a group
or a word, and `read_report` brings a whole edition with its SQL.
`src/agent/topics.py` has the names that tie a title to a line, a subject or a
group.

Short editions alternate between two **modes**:

- **deep-dive** — digs into a thread from a previous edition, or
- **new angle** — investigates something not yet covered.

Repeating a finding with the same framing is forbidden; revisiting a metric is
only allowed when there is new information (a new month, a new cut, a cause).

**Corrections.** Published editions are never rewritten. What they got wrong
stays in the prompts of the agent, the reviewer and the chat, from two sources:

- `src/story/corrections.toml`, written by hand. Each batch is printed once, as a
  page of the next deck.
- the manifest, which records every slide that corrects an earlier edition. The
  slide says so at the top and quotes the old finding in the footer, and the
  code only accepts words that were really published.

Each corrected subject also becomes a test. A `dbt` test keeps the right figure
and warns, on every load, if it changes. And [evals/report](evals/report/README.md)
(in Portuguese) puts the same errors, as slides, in front of the reviewer, and asks
the author again the questions that old editions answered badly. That part calls the
models, so it is run by hand, before a change of model or prompt.

A published report is visible to the next run immediately, with no PR merge to
wait for. Old in-repo reports enter the bucket via a one-off backfill:

```bash
uv run python scripts/backfill_reports_to_gcs.py   # idempotent
```

### E-mail delivery

After publishing to GCS, the run e-mails the edition through
[Brevo](https://www.brevo.com)'s transactional API. The e-mail
(`src/story/mail.py`) is the executive summary of the deck: the main message in
the subject, then three figures, each with its message, all of them already
tested and reviewed as page 2. Below come the alert of the pulse, the
corrections, if any, and what is attached: the PDF, the PowerPoint and the SQL.
It fits phones, and Outlook, which draws mail with Word.

Configured via env — `BREVO_API_KEY` (Brevo > SMTP & API > API keys),
`REPORT_EMAIL_FROM` (a sender **verified** in Brevo, under Senders & IPs) and
`REPORT_EMAIL_TO` (accepts a comma-separated list). If any of them is missing
the send is **skipped** with a warning; delivery is best-effort and never
fails the run (the report is already published).

### Running locally

```bash
# Prerequisites: ANTHROPIC_API_KEY (or CLAUDE_CODE_OAUTH_TOKEN, see below)
# in .env and the reports bucket created. The Claude Code CLI comes with the SDK.
# LibreOffice is only needed for the PDF; without it the deck is still made.
uv run dbt parse --project-dir dbt --profiles-dir dbt   # builds the glossary
uv run python -m src.agent.main --dry-run   # only writes reports/dry-run/, e-mail included
uv run python -m src.agent.main             # publishes to GCS and sends the e-mail
uv run python -m src.agent.main --edition completa   # instead of what is due today
```

Each edition leaves these files in the bucket, all named after the date
(`2026-12-28`, and `_2`, `_3`… for reruns on the same day):

```
decks/<year>/<stem>.pptx · .pdf · .json   # the deck, and its data and checks
reports/<year>/<stem>.md                  # text version, read by the next runs and the chat
queries/<year>/<stem>.sql.md              # the SQL of every query
logs/<year>/<stem>.jsonl                  # run log
manifest.json                             # index: titles, open questions, corrections
```

## Analyst chat

A multi-turn chat (`src/chat/`) for talking about the published reports and
digging deeper: the agent has the same memory as the weekly one, finds what was
published on a subject with `search_reports`, pulls full reports via
`read_report` (with the appendix SQL) and runs fresh BigQuery queries — same
tools, same default-deny gate and same provider toggle (Anthropic or local LM
Studio).

```bash
make chat-ui     # web UI (Streamlit, http://localhost:8501)
make chat        # or the terminal REPL: uv run python -m src.chat.cli
```

In the UI: a sidebar with the published reports (dates + titles from the
manifest, an **Explore** button to pull a report into the conversation),
answers with the tool calls visible (`read_report`, `run_sql`…), session cost
(anthropic provider) and **New conversation** to reset the context. The
conversation lives in a multi-turn `ChatSession` per browser tab (sync/async
bridge in `src/chat/bridge.py`).

REPL commands: `/reports` (topics already covered), `/custo` (session cost),
`/sair` (quit). Guardrails: `CHAT_MAX_TURNS` per question and
`CHAT_MAX_BUDGET_USD` for the whole conversation (anthropic provider only;
local is free). Prerequisites: populated bucket + GCP credentials; `dbt parse`
enriches the glossary (optional).

**Web news (optional):** with a `TAVILY_API_KEY` in `.env` (free tier at
<https://tavily.com>), the chat gains the `search_news` tool — recent news
about insurers (partnerships, M&A, regulation) as **context** for the numbers,
always cited with source + date + link, never as a source of figures. Capped
at `NEWS_MAX_SEARCHES` searches per conversation (default 5). Without the key
the tool isn't registered and nothing changes. (Enabling it in the weekly
report is a future PR.)

### Running with a local model (LM Studio)

LM Studio (>= 0.4.1) exposes an **Anthropic-compatible** endpoint
(`/v1/messages`), so the same Agent SDK works pointed at it — no Anthropic API
key required:

1. In LM Studio: load the model with a **context window >= 25k tokens** (the
   SDK is context-heavy) and start the local server (Developer tab, port 1234).
2. In `.env`:

   ```
   AGENT_PROVIDER=local
   AGENT_MODEL=google/gemma-3-27b      # the model id in LM Studio
   LMSTUDIO_BASE_URL=http://localhost:1234
   ```

3. `uv run python -m src.agent.main` — publishes to GCS and sends the e-mail
   as usual (the USD budget cap doesn't apply; `AGENT_MAX_TURNS` still does).

> **Caveat:** the agent depends on reliable *tool calling* (many `run_sql`
> calls). Gemma is weak at it; if it doesn't emit tool calls properly, models
> like **Qwen3** (14B / 30B-A3B) have much better native function calling in
> LM Studio. The Anthropic path remains the weekly workflow's default — local
> mode is manual/experimental.

### In production (GitHub Actions)

- **`insights.yml`** — **weekly** `schedule` (Mondays 14:47 UTC, ~2 h after
  the ingest) + `workflow_dispatch`, where you can ask for a given edition. Runs
  with `AGENT_MODEL=claude-opus-5-6`, `AGENT_EFFORT=high` and a budget of up to
  US$ 3.00 per full deck, plus US$ 1.50 for its review, and half of both for a
  short one (the local default stays sonnet/1.50). The model is pinned by its full ID, and the Claude Code CLI by
  `uv.lock`, since it ships inside the Agent SDK wheel. Authenticates to
  GCP via Workload Identity Federation (SA `bq-agent-readonly`: BigQuery read
  + `objectAdmin` on the reports bucket), runs the agent, **publishes to GCS**
  and sends the e-mail. Nothing is committed to the repo; the scratch copies
  become a workflow artifact (7 days) as a safety net. One run at a time
  (`concurrency`): the bucket manifest says which edition is due, and a run that
  finds that week's edition already out stops there.
- **`ingest.yml`** — `schedule` on **Mondays, Tuesdays and Thursdays** (12:17
  UTC; GitHub often starts it hours later) + `workflow_dispatch`. SUSEP
  regenerates its file on Mondays, and the other two days are there for when its
  site is down. Authenticates to GCP with a **JSON key** (`GCP_SA_KEY`, the write
  SA `susep-ingest`), runs `python -m src.main`
  (scrape → cheap pre-check → ingest only on change → `dbt build`). With no new
  dump, `dbt build` still runs if the dbt project changed since the last one, so
  a merged model or seed reaches the marts within days. It e-mails what needs a
  person (see *A failure repairs itself* above), and nothing in an ordinary run.
  Whenever the marts are rebuilt it triggers `insights.yml`, which decides if an
  edition is due. One ingest at a time (`concurrency`), since it writes to GCS/BQ
  and rebuilds the marts. The manual run has an `accept_changes` box, for a file
  that was refused and is right.
- **`ci.yml`** — on push/PR: ruff + mypy + pytest + secret scan (gitleaks).
- **Required secrets/vars:** secrets `ANTHROPIC_API_KEY` (or
  `CLAUDE_CODE_OAUTH_TOKEN` — bills the subscription, see below),
  `GCP_WIF_PROVIDER`, `GCP_AGENT_SA` (insights, read-only), `GCP_SA_KEY`
  (ingestion, write), `BREVO_API_KEY`, `REPORT_EMAIL_FROM`,
  `REPORT_EMAIL_TO`; variable `GCP_PROJECT_ID`.
- **Subscription billing (optional):** `claude setup-token` (Pro/Max plan)
  generates a ~1-year OAuth token; saved as the `CLAUDE_CODE_OAUTH_TOKEN`
  secret it **wins** over the API key and agent runs consume the
  subscription's quota (shared with interactive Claude Code usage) instead of
  API credits. To go back to the API, just delete the secret.
  `AGENT_MAX_BUDGET_USD` still applies as a guardrail (cost becomes an
  estimate).

### Git workflow

- Work happens on feature branches (`feat/`, `fix/`, `chore/`) merged into
  `main` via PR; every PR runs CI (ruff + mypy + pytest + secret scan).
- [Conventional Commits](https://www.conventionalcommits.org/).

## Repository layout

```
susep-ses-pipeline/
├── .github/workflows/            # ci.yml (lint/test/secret-scan) · ingest.yml · insights.yml
├── infra/                        # Terraform (datasets, buckets, SAs, IAM, WIF)
├── scripts/
│   ├── bootstrap/                # residual provisioning (APIs + ingestion_log)
│   ├── backfill_reports_to_gcs.py
│   └── deck_font_widths.py       # regenerates the widths the slide engine measures text with
├── src/
│   ├── main.py                   # ingestion pipeline entrypoint
│   ├── config.py                 # loads env vars
│   ├── ingestion/                # scraper, hasher, downloader
│   ├── bronze/                   # unzip → parquet
│   ├── storage/                  # GCS object I/O (upload/download/parse gs://)
│   ├── loaders/                  # GCS → BigQuery (load_table_from_uri)
│   ├── state/                    # ingestion_log, version of the marts
│   ├── agent/                    # insights agent (tools, glossary, history, prompt)
│   ├── story/                    # slides sent by the agent: references, tests, corrections
│   ├── deck/                     # slide engine: deck spec → editable .pptx → PDF
│   └── chat/                     # multi-turn analyst chat (CLI + Streamlit)
├── dbt/
│   ├── models/                   # staging (typed views) + marts (facts, indicators, pulse + dims)
│   ├── seeds/                    # CNSeg lines crosswalk, pro forma groups, portfolio events
│   └── macros/                   # definitions of the metrics, br_to_numeric, generate_schema_name
├── reports/                      # local run scratch (source of truth = GCS bucket)
├── evals/                        # evaluations of the agents, by hand and outside CI (precisao, report)
├── tests/                        # mirrors src/ (pytest + fakes; no network/creds)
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
  as the read-only `bq-agent-readonly` via WIF; ingest as `susep-ingest`).
  On Airflow, both tasks run as the VM's single SA (`airflow-vm@`, ADC from
  the metadata server, no key files; data-side grants live in `infra/`), so
  the insights task technically holds write access it doesn't need. Accepted
  for a solo-maintained platform; the documented hardening path is per-task
  service accounts via SA impersonation inside the containers.

## Out of scope (for now)

- The other fact CSVs in the zip (reinsurance, capitalization, private
  pension…); the domain/lookup tables are already ingested.
- dbt silver/gold layers and dev vs prod separation.
- Migrating the ingest to WIF (it uses a SA JSON key today) and Slack alerts.

## License

[MIT](LICENSE).
