# RetailIQ Pipeline Runbook

**Status:** Operational instructions for the local synthetic-data pipeline.
This document does not imply Fabric deployment or reviewer approval.

## Prerequisites

- Work from the repository root.
- Use the project's installed `.venv` and dependencies.
- Ensure the synthetic source files are present and readable:
  `data/raw/sales.csv` and `data/raw/retail_operations.db`.
- Do not regenerate or manually edit the baseline source data as part of a
  normal run. The orchestrator intentionally does not invoke
  `scripts/generate_data.py`.

## Run the pipeline

On Windows PowerShell:

```powershell
.venv\Scripts\python.exe -m orchestration.pipeline
```

On Linux:

```sh
./.venv/bin/python -m orchestration.pipeline
```

The orchestrator calls, in order:

1. Source file, CSV header, and SQLite table availability checks.
2. Activity 03 ingestion and validation.
3. DuckDB raw-source loading.
4. dbt build and model tests.
5. Independent warehouse reconciliation.
6. Gold export into a run-specific staging directory.
7. Final validation, publication, and audit.

The command uses the project `.venv` when available. It returns a non-zero
exit code if a required task or the final audit fails. Retryable failures are
attempted at most three times with exponential backoff. Schema and data
validation failures are not retried.

Default task timeouts are defined in `orchestration/config.py`. Override
individual timeouts in seconds on the command line, for example:

```powershell
.venv\Scripts\python.exe -m orchestration.pipeline --timeout dbt_build=1200 --timeout ingestion=600
```

Use the same Python environment to run checks:

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\ruff.exe check .
```

## Verify a successful run

- Confirm the command exits with status zero and prints
  `"overall_pipeline_status": "completed"`.
- Inspect the matching report under `evidence/07_orchestration/runs/`.
  Confirm every required task succeeded, the Gold manifest was published, and
  the report has source/output counts and a passed financial reconciliation.
- Confirm `data/gold/manifest.json` identifies the same
  `pipeline_run_id` as the report and lists all nine Parquet datasets.
- Confirm the financial totals remain gross revenue `6756895.91`, refunds
  `424108.86`, and net revenue `6332787.05`.
- Check `evidence/07_orchestration/alerts/` if the run failed. No external
  email or alert delivery is configured.

The two-run idempotency verification is recorded at
`evidence/07_orchestration/idempotency_verification.json`.

## Prepare the Fabric integration package

Run local preparation only after a successful orchestration run has published
`data/gold/manifest.json`:

```powershell
.venv\Scripts\python.exe scripts\prepare_fabric_upload.py
```

The script verifies the Gold manifest against its successful run report,
ingestion summary, and warehouse reconciliation. It creates:

- `data/fabric_upload/bronze/`: the original `sales.csv` unchanged and CSV
  extracts of the original SQLite customers, products, and returns tables.
- `data/fabric_upload/silver_reference/`: the four validated
  `data/processed/*.parquet` files, copied without transforming them.
- `data/fabric_upload/gold/`: the nine already exported dbt dimension, fact,
  and analytics Parquet files. The script does not invoke dbt or recalculate
  Gold models.
- `data/fabric_upload/manifest.json`: provenance, SHA-256 checksums, schemas,
  record counts, source mappings, synthetic classification, and calculated
  financial reconciliation.
- `evidence/06_fabric_medallion/fabric_upload_manifest.json`: the sanitized
  evidence copy of the package manifest.

The command exits non-zero if the source provenance, expected counts, actual
financial calculations, Silver reference, or Gold exports fail verification.
Confirm the manifest reports status `completed`, financial reconciliation
`passed`, and the expected baseline before proceeding. The local package is
ignored by Git; the evidence manifest does not contain business rows.

## Manual OneLake upload and Fabric notebook sources

Initial upload is manual; the local preparation script does not connect to
OneLake. In the target Fabric Lakehouse, upload the *contents* of
`data/fabric_upload/` under `Files/retailiq/`, preserving the `bronze/`,
`silver_reference/`, and `gold/` directories and placing `manifest.json`
directly under `Files/retailiq/`.

Attach that Lakehouse to a Fabric PySpark notebook and use the sources in
`fabric/notebooks/` in order:

1. `01_bronze_ingestion.py` reads original CSVs with explicit schemas and
   overwrites `bronze_*` Delta tables with source metadata.
2. `02_silver_transformation.py` performs typed transformations, data-quality
   checks, quarantine, and exact comparison with the packaged Silver
   references before replacing `silver_*` tables.
3. `03_gold_publication.py` reconciles dbt facts and dimensions against Silver
   and publishes `gold_*` tables only after the checks pass.
4. `04_medallion_validation.py` verifies layer counts, keys, referential
   integrity, financial totals, and published Gold contents against the dbt
   Parquet exports.

These are notebook source files, not locally executable Spark jobs. They
require the Fabric Spark session and attached Lakehouse. Fabric execution,
manual OneLake upload, and pipeline automation are separate steps and have
not been performed or verified here.

The notebooks use flat prefixed names and unqualified Spark table writes. In
a schema-enabled Lakehouse's SQL endpoint, qualify tables with `dbo.`, such
as `dbo.silver_sales`; for Spark notebook operations use the flat table name
`silver_sales`.

## Investigate a failure

1. Record the pipeline run ID and failed task from the command output.
2. Read that run's report in `evidence/07_orchestration/runs/`; inspect the
   task's error messages, attempt count, and any tasks marked skipped.
3. If present, read the matching structured alert in
   `evidence/07_orchestration/alerts/` for the recommended corrective action.
4. For ingestion failures, inspect
   `evidence/03_data_ingestion/ingestion_summary.json` and
   `data/quarantine/`. Do not bypass validation or silently accept rejected
   baseline records.
5. For dbt or warehouse failures, inspect `dbt_retail/logs/`,
   `dbt_retail/target/run_results.json`, and
   `evidence/05_dbt_modelling/warehouse_reconciliation.json`.
6. For export failures, inspect the run-specific
   `data/gold/.orchestration-staging-<run-id>/` directory and filesystem
   permissions. The orchestrator removes a failed run's staging directory
   during normal exception handling.

## Safe reruns and recovery

- Correct the underlying source, environment, schema, model, or disk issue
  before rerunning. Deterministic validation failures will not improve by
  retrying.
- Reruns replace local staging, DuckDB raw tables, and Gold outputs
  deterministically; they do not append duplicate rows.
- Never run concurrent orchestration processes. An exclusive lock is stored
  at `data/warehouse/.retailiq_pipeline.lock`.
- If a lock exists, first confirm that no orchestration process is active and
  inspect its recorded PID and timestamp. Do not automatically delete it. Only
  after confirming it is stale, remove that exact lock file and retry.
- The Gold manifest is the readiness marker. It is published after all staged
  files and reconciliation checks pass. During publication, the previous
  manifest is removed before files are replaced; if a replacement fails, no
  readiness manifest is left for the partial set. A failure before publication
  begins leaves the previous successful Gold set as the last ready output.
- If the machine or process is forcibly terminated, inspect the exact
  run-specific staging directory and lock before cleanup. Do not delete broad
  directories or remove unrelated evidence.
- The pipeline does not deploy to Fabric, send external alerts, or regenerate
  source data. Gold files are local outputs for future Fabric integration.

  ## Activity 12 RAG knowledge assistant

  Copy `.env.example` to `.env` only if optional Gemini answer generation is
  needed. Set `GEMINI_API_KEY` and a `GEMINI_MODEL` available to the API project.
  Offline embeddings and offline excerpt answers do not call Gemini.

  From the repository root, build references from the current successful Gold
  export, ingest Markdown, and ask an offline question:

  ```powershell
  uv run python scripts/build_knowledge_base.py
  uv run python scripts/ingest_rag.py
  uv run python scripts/run_rag.py --offline "What date determines a monthly refund?"
  ```

  Optional Gemini-grounded wording is explicit:

  ```powershell
  uv run python scripts/run_rag.py --mode llm "What is included in gross profit?"
  ```

  If Gemini configuration, quota, network, or structured output is unavailable,
  the command returns validated local excerpts with citations and records the
  fallback reason. The assistant does not use arbitrary LLM-generated SQL.
  Numerical questions are answered only through deterministic mappings to the
  existing approved, read-only NLQA query catalog; unsupported measures or
  periods are reported unavailable.

  Run the fixed local retrieval evaluation and inspect its actual result files:

  ```powershell
  uv run python scripts/evaluate_rag.py
  Get-Content evidence\12_rag_pipeline\retrieval_evaluation.json
  ```

  The evaluation uses local all-MiniLM-L6-v2 embeddings and no LLM
  answer-generation requests. It includes a proposed 80% Hit Rate@3 threshold
  and reports the measured metrics whether or not that target is met. Rerunning
  `scripts/ingest_rag.py` is safe: unchanged chunks reuse embeddings, modified
  documents replace stale chunks, and removed Markdown documents are deleted
  from the collection.

  The collection is local at `data/vector_db/` and excluded from Git. If it
  must be rebuilt, first ensure no assistant process is using it, then remove
  only the specific `data\vector_db\chroma` directory and rerun ingestion. The
  assistant does not inherit Fabric semantic-model RLS and is not production
  secured; never use it to answer against real customer data.

  On first use, Chroma may need network access to download its public
  all-MiniLM-L6-v2 ONNX model into the local user cache. Embedding and retrieval
  then run locally and do not require Gemini credentials.

## Activity 15 Docker deployment

### Prerequisites and build

- Install Docker Engine or Docker Desktop with the Compose plugin.
- Run the local orchestration pipeline successfully first. The image uses the
  actual validated `data/gold/` Parquet exports and
  `data/warehouse/retailiq.duckdb`; it does not regenerate or overwrite them.
- Build from the repository root. The first build needs network access for the
  pinned uv image, locked Python dependencies, and Chroma's Linux
  all-MiniLM-L6-v2 ONNX model.

```powershell
docker compose config --quiet
docker compose build
```

The Dockerfile uses Python 3.12, pinned uv, `uv sync --locked`, a dependency
cache layer, and non-root UID/GID 10001. The image excludes the Windows
`.venv`, local Chroma index, raw/processed source datasets, evidence, and
credentials. It copies only application code, validated Gold/warehouse data,
and synthetic Markdown knowledge documents. `scripts/container_init.py`
checks the analytical baseline, idempotently initializes the Linux Chroma
collection, verifies writable volumes, and starts the existing Streamlit app.

The container mounts warehouse, Gold, and knowledge inputs read-only. Docker
named volumes persist operational JSONL logs and the Chroma index. The
container listens on port 8501 but Compose publishes it only at
`127.0.0.1:8501`. Offline is the default. Optional Gemini credentials may be
provided through an ignored root `.env` file:

```dotenv
GEMINI_API_KEY=your-key
GEMINI_MODEL=your-verified-model
```

Do not put secrets in `compose.yaml`, the Dockerfile, or committed files.
Compose passes these values at runtime; they are not baked into the image.
Token prices remain unconfigured unless independently verified.

### Start, health, smoke tests, and persistence

```powershell
docker compose up -d
docker compose ps
curl.exe http://localhost:8501/_stcore/health
docker compose exec -T retailiq python scripts/container_smoke_test.py --save-persistence-baseline
docker compose restart retailiq
docker compose exec -T retailiq python scripts/container_smoke_test.py --verify-persistence
```

The smoke test verifies application imports, actual analytical totals
(gross `6756895.91`, refunds `424108.86`, net `6332787.05`), cited offline
retrieval, rejection of unauthorized mutations, and a real monitoring event.
The persistence baseline records the vector collection's IDs and log count in
the monitoring volume; the second invocation compares those after restart.
The app is available at [http://localhost:8501](http://localhost:8501).

Use `docker compose logs -f retailiq` to follow startup and runtime output.
`docker compose restart retailiq` restarts without deleting state.
`docker compose down` stops and removes the container but keeps named volumes.
`docker compose down -v` deletes the persistent monitoring and vector-index
data and should only be used when that loss is intended.

### Troubleshooting and boundaries

- **Health check fails:** inspect `docker compose logs retailiq`; startup
  validates the Gold manifest/data and attempts knowledge ingestion before
  Streamlit starts.
- **Gold data is missing or stale:** rerun the local orchestration pipeline,
  then recreate the container. Gold and warehouse are read-only mounts and are
  not repaired by container startup.
- **Cannot write logs or Chroma data:** check Docker named-volume availability
  and that the container is running as UID/GID 10001. Do not mount the entire
  repository over `/app`.
- **Gemini is unavailable or quota-limited:** use offline mode; knowledge
  excerpts and local embeddings do not need Gemini. Verify optional runtime
  model/key configuration separately.
- **First build or model download fails:** restore network access and retry
  `docker compose build`. The Linux embedding model is prepared in the image;
  no Windows cache or vector index is assumed portable.

The image packages the application, not Microsoft Fabric or Power BI. Their
services remain external. The local assistant does not inherit Fabric RLS and
must not be represented as production-secured.

## Activities 16–19 final local validation

The GitHub workflow is `.github/workflows/ci.yml`. It requires no Gemini or
Fabric credentials and runs the same offline gates before its container smoke
test. A local workflow file does not establish a successful hosted Actions
run.

For a complete local validation, use the repository uv environment and save
the JUnit and Ruff outputs because `scripts/final_validation.py` includes
those actual results in its report:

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

The sequence reuses the existing synthetic inputs. Run
`uv run python scripts/generate_data.py` only when those raw inputs are missing
in a fresh checkout.

The final validator reads actual source, Silver, Gold, DuckDB, dbt,
orchestration, idempotency, evaluation, monitoring, Docker, and Git evidence.
It writes JSON/Markdown to `evidence/19_final_validation/` and refreshes
`evidence/EVIDENCE_INDEX.md` plus `evidence/evidence_manifest.csv`. Required
local-check failures return non-zero. Fabric/Power BI execution, effective
user-level RLS, live Gemini, and hosted CI remain explicitly blocked or
unverified when their external evidence is absent.
