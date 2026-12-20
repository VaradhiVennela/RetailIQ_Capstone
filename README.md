# RetailIQ Capstone

RetailIQ is a synthetic-data capstone project. All retail source data in this
repository is generated and contains no real personal information.

## Activity 03: source ingestion

The ingestion pipeline extracts sales from `data/raw/sales.csv`, and customers,
products, and returns from `data/raw/retail_operations.db`. It validates source
schemas and business rules, quarantines rejected records, and replaces local
Parquet staging outputs in `data/processed/`. Run-specific audit reports are
written under `evidence/03_data_ingestion/`.

Use the project Python environment (Python 3.12 or newer) and install the
declared dependencies, then run:

```powershell
python -m ingestion.pipeline
python -m pytest
ruff check .
```

The ingestion command exits non-zero on extraction, schema, reconciliation, or
loading failures. Its latest audit is
`evidence/03_data_ingestion/ingestion_summary.json`; each execution also gets a
unique report under `evidence/03_data_ingestion/runs/`.

The Parquet outputs are local staging files for later integration work. This
activity does not implement the dbt, Fabric, Power BI, or AI/ML layers.

## Activities 04–05: warehouse and orchestration

Activity 04 builds the DuckDB/dbt warehouse, runs model tests and independent
financial reconciliation, and exports nine tested dimensions, facts, and
analytics datasets to `data/gold/`. The exports are local files for future
Microsoft Fabric integration; no Fabric deployment is performed.

Activity 05 orchestrates the existing project commands in dependency order:
source checks, ingestion, DuckDB source loading, dbt build, warehouse
reconciliation, Gold export, and final audit/publication. It uses the project
`.venv`, does not regenerate source data, and exits non-zero on failure. Retry
limits, backoff, timeouts, locking, run reports, local failure alerts, and
manifest-last publication are described in [docs/RUNBOOK.md](docs/RUNBOOK.md).
Failure alerts are saved locally; no email or external notification is sent.

Run the complete pipeline from the repository root with the project environment:

```powershell
python -m orchestration.pipeline
```

For example, task timeouts can be overridden with
`--timeout dbt_build=1200 --timeout ingestion=600`. Do not run
`scripts/generate_data.py` as part of routine orchestration; source datasets
are generated separately and are expected to remain synthetic.

Each run writes an audit report to `evidence/07_orchestration/runs/`. Failed
runs also write a structured local alert to
`evidence/07_orchestration/alerts/`. A Gold manifest is published only after
the staged exports, reconciliation evidence, and financial totals pass final
validation. Two-run content comparison evidence is stored at
`evidence/07_orchestration/idempotency_verification.json`.

Run automated checks from the same environment:

```powershell
python -m pytest
ruff check .
```

## Activity 11B: Natural-Language Business Q&A

The local Q&A component uses Gemini only to select an approved query ID and
validated parameters. It never executes model-generated SQL. Query templates
run against the existing validated DuckDB Gold models in read-only mode; the
answer is calculated locally with exact `DECIMAL` values.

Copy `.env.example` to `.env`, provide `GEMINI_API_KEY`, and set
`GEMINI_MODEL` to a model you have verified supports Gemini structured JSON
outputs. The project intentionally does not assume a model name. Keep `.env`
local; it is ignored by Git.

Ask one question:

```powershell
uv run python scripts/run_nlqa.py "What was total gross revenue?"
```

Compare baseline and enhanced schema metadata over the fixed 15-question
dataset:

```powershell
uv run python scripts/evaluate_nlqa.py
```

Each run is checkpointed under a model- and configuration-specific directory
inside `evidence/11_nlqa/runs/`. Baseline and enhanced runs use the same
`GEMINI_MODEL`; use `--resume` to continue the most recent matching checkpoint
without repeating completed questions. Daily quota exhaustion stops further
evaluation, records Gemini's retry delay, and marks untouched cases as not
evaluated. Incomplete/quota-blocked runs are not reported as successful.

The report separates end-to-end accuracy (all 15 questions), answered-question
accuracy, evaluation coverage, API failures, and latency. If credentials or the
selected model are unavailable, the command records a blocked evaluation and
does not claim a live LLM score. The fixed dataset and expected answers are
kept separate from the LLM prompt. Baseline metadata contains only Gold table
and column names/types; enhanced metadata adds business descriptions,
synonyms, metrics, grain, relationships, and date-reporting rules. Everything
else in the evaluation remains identical.

## Activity 12: Integrated local RAG assistant

The local assistant indexes 20 synthetic demonstration and technical Markdown
documents plus traceable analytical references generated from a successfully
validated Gold export. ChromaDB persists the `retailiq_knowledge` collection
under `data/vector_db/`, using its local all-MiniLM-L6-v2 ONNX embedding
function. Ingestion is idempotent and removes stale chunks when documents are
updated or deleted. Chroma downloads its public ONNX model into the local user
cache on first embedding use; this does not call Gemini.

Knowledge questions return offline cited excerpts by default; optional
`--mode llm` uses Gemini only to write evidence-grounded prose with validated
citations. Exact supported numerical questions route to the existing
parameterized, read-only NLQA query catalog. Unsupported analytical questions
abstain; arbitrary model-generated SQL is never executed. Similarity distance
is a retrieval signal, not a probability of correctness.

Build and ingest the knowledge base, then ask a question or run the fixed
offline retrieval evaluation:

```powershell
uv run python scripts/build_knowledge_base.py
uv run python scripts/ingest_rag.py
uv run python scripts/run_rag.py --offline "How are refunds assigned to a reporting month?"
uv run python scripts/run_rag.py --mode llm "What does gross profit include?"
uv run python scripts/evaluate_rag.py
```

The retrieval evaluation is separate from live LLM answer evaluation and
writes actual JSON/CSV results under `evidence/12_rag_pipeline/`. The proposed
initial Hit Rate@3 acceptance threshold is 80%; reports show actual metrics
even when the target is missed. Synthetic fictional policies are explicitly
labelled. Local RAG does not inherit Fabric semantic-model row-level security
and is not production-secured.

## Activity 13: AI evaluation, security, and guardrails

Activity 13 reuses the established NLQA query catalogue and independent
expected-answer calculation, RAG retrieval dataset, citation validator, and
read-only DuckDB execution. Its fixed 40-case suite contains 20 knowledge
questions, 10 analytical questions, 5 unanswerable questions, and 5 adversarial
questions. Analytical expected answers are independently calculated from the
validated fact and dimension tables.

Run the deterministic CI-compatible evaluation and the separate mocked
security/reliability probes:

```powershell
uv run python scripts/run_ai_evaluation.py --offline
uv run python scripts/run_ai_evaluation.py --mode mocked
```

`--mode offline` remains an equivalent spelling. The offline command exits
nonzero if any configured acceptance threshold is
missed. Reports are written to `evidence/13_ai_evaluation/` and include
Hit Rate@3, Recall@3, MRR, numerical accuracy, citation validity, abstention,
security rejection, database checksum, and mean/median/P95 latency. Mocked
provider responses and failures are labelled separately and make no Gemini
requests.

Live Gemini evaluation is optional and must be requested explicitly:

```powershell
uv run python scripts/run_ai_evaluation.py --mode live
```

It uses `GEMINI_API_KEY` and `GEMINI_MODEL`. Missing configuration, provider
errors, or quota exhaustion are recorded as API-blocked or incomplete, never
as successful live answers. Live mode has not been run as part of the
deterministic offline evaluation.

See [docs/model_card.md](docs/model_card.md),
[docs/prompt_card.md](docs/prompt_card.md), and
[docs/ai_risk_assessment.md](docs/ai_risk_assessment.md) for model
configuration, prompt versions, limitations, and oversight requirements. The
local assistant does not inherit Fabric RLS and is not production-secured.

## Activity 14: monitoring, tracing, and observability

The existing RAG and direct NLQA entry points now produce unique trace IDs and
record actual input-validation, security, routing, retrieval, generation, SQL,
and response-validation timings. The `ObservedRAGAssistant` and
`ObservedBusinessQA` adapters persist sanitized JSON Lines events to
`data/monitoring/assistant_requests.jsonl`. Raw prompts, API keys, and
environment-variable values are not written to these operational logs.

Generate a small set of real offline demonstration requests, then start the
local dashboard:

```powershell
uv run python scripts/generate_monitoring_traffic.py
uv run streamlit run apps/retailiq_monitor.py
```

The traffic script uses the current local assistant and synthetic knowledge
base/Gold warehouse. It includes legitimate knowledge and SQL questions, an
unsupported analytical question, and an adversarial prompt. It records actual
responses and elapsed times in the JSONL log and writes a per-run summary under
`evidence/14_observability/`. It does not generate token usage or latency
values. Offline requests have no API cost; unknown live pricing is shown as
unavailable, not zero.

Optional cost estimates require actual Gemini token usage and an explicit
per-model `RETAILIQ_TOKEN_PRICES_JSON` configuration, with `verified: true`.
Operators must verify rates against an authoritative billing source before
configuring them; the project supplies no default prices. The environment
example intentionally leaves this setting blank. Traffic is labeled as
`offline`, `live`, `mocked`, or `development_test`; these categories are
never merged in the dashboard.

Monitoring is local-only. Logs are excluded from Git, and no external tracing,
alert delivery, hosted analytics, or production access-control enforcement is
provided. The local assistant does not inherit Fabric RLS.

## Activity 15: Docker deployment

The local dashboard and offline RAG assistant can run in a Linux Docker
container. Docker Compose mounts the validated Gold datasets, DuckDB warehouse,
and synthetic knowledge documents read-only. Monitoring logs and the Linux
Chroma index use persistent named volumes. The container runs as UID 10001,
binds only to host loopback, and defaults to offline operation.

Prerequisites are Docker Engine/Desktop with Compose support and a successful
local Activity 05 orchestration run (the validated Gold exports and warehouse
must exist). Build and start from the repository root:

```powershell
docker compose build
docker compose up -d
docker compose ps
curl.exe http://localhost:8501/_stcore/health
```

Open [http://localhost:8501](http://localhost:8501). The image includes the
Linux all-MiniLM-L6-v2 ONNX embedding model so the first build needs internet
access to fetch dependencies and that model. After assets are built into the
image, offline operation does not require Gemini or model-download network
access. Optional Gemini answer generation can be configured at runtime through
`.env` using `GEMINI_API_KEY` and `GEMINI_MODEL`; credentials are not copied
into the image.

Run the in-container smoke checks and verify named-volume persistence across a
restart:

```powershell
docker compose exec -T retailiq python scripts/container_smoke_test.py --save-persistence-baseline
docker compose restart retailiq
docker compose exec -T retailiq python scripts/container_smoke_test.py --verify-persistence
```

Use `docker compose logs -f retailiq` to inspect startup errors,
`docker compose restart retailiq` to restart, and `docker compose down` to stop
while retaining data. `docker compose down -v` also deletes the persistent
monitoring and vector-index volumes. See [docs/RUNBOOK.md](docs/RUNBOOK.md) for
details and troubleshooting.

This is a local demonstration deployment, not production security. It does
not deploy to Microsoft Fabric or Power BI, and the local assistant does not
inherit Fabric semantic-model row-level security (RLS).

## Activities 16–21: CI and submission readiness

The GitHub Actions workflow at [.github/workflows/ci.yml](.github/workflows/ci.yml)
runs on pushes and pull requests targeting `main`, plus manual dispatch. It
uses Linux, Python 3.12, pinned uv, and the lockfile. It creates deterministic
synthetic sources, runs Ruff, pytest/JUnit, ingestion/orchestration/dbt and
financial reconciliation, offline RAG/AI gates, then builds and smoke-tests
the Docker image including persistence after restart. No Gemini or Fabric
credentials are required. Reports are uploaded even when a prior check fails.
The workflow file does not establish a successful hosted Actions run.

Run the local offline evaluations and final validation from the repository
root:

```powershell
New-Item -ItemType Directory evidence\19_final_validation -Force | Out-Null
uv sync --locked --all-groups
uv run ruff check . 2>&1 | Tee-Object -FilePath evidence\19_final_validation\ruff-output.txt
uv run python -m orchestration.pipeline
uv run python -m pytest -q --junitxml=evidence/19_final_validation/pytest-junit.xml
uv run python scripts/build_knowledge_base.py
uv run python scripts/ingest_rag.py
uv run python scripts/evaluate_rag.py
uv run python scripts/run_ai_evaluation.py --mode offline
uv run python scripts/final_validation.py
```

The commands reuse the existing synthetic source files. Run
`uv run python scripts/generate_data.py` only if a fresh checkout is missing
the raw inputs; it deterministically regenerates them.

`final_validation.py` records required local
failures as a nonzero exit; cloud-only checks remain `BLOCKED` or
`NOT_VERIFIED`. JSON and Markdown reports are written under
`evidence/19_final_validation/`; the evidence inventory is
[EVIDENCE_INDEX.md](evidence/EVIDENCE_INDEX.md) and
[evidence_manifest.csv](evidence/evidence_manifest.csv).

The documentation set includes the [architecture](docs/ARCHITECTURE.md),
[data lineage](docs/data_lineage.md), [testing results](docs/testing_and_results.md),
[deployment](docs/deployment.md),
[security and governance](docs/security_and_governance.md),
[limitations](docs/limitations.md), and
[troubleshooting](docs/troubleshooting.md). The
[submission](docs/CAPSTONE_SUBMISSION_DRAFT.md) and
[technical preparation](docs/TECHNICAL_PREPARATION_DRAFT.md) documents are
drafts for manual review against the official template and evidence.

No commit or push is performed automatically. Inspect `git status --short`,
stage only reviewed project files, and configure a GitHub remote before
expecting a hosted CI run. Fabric cloud execution, effective user-level RLS,
Power BI saved report name/visuals, and performance benchmarks still need
manual evidence; see the evidence checklist.