# RetailIQ Architecture — Draft

**Status:** Working technical description; not reviewed or approved.

All current business data is deterministic and synthetic. No real personal
information or production retailer data is used.

## Activity 03 to Activity 04 flow

```text
data/raw/sales.csv -------------------------+
data/raw/retail_operations.db --------------+--> Activity 03 validation
                                                   |
                                     data/processed/*.parquet
                                                   |
                         scripts/load_dbt_sources.py
                                                   |
                             DuckDB raw schema
                                                   |
               dbt staging views -> intermediate views
                                                   |
                  dimensions + transaction facts
                                                   |
                               analytics marts
                         /                     \
      warehouse_reconciliation.json       data/gold/*.parquet
                                               + manifest.json
                                                   ^
                                                   |
                                          Activity 05 orchestration
```

The persistent analytical database is `data/warehouse/retailiq.duckdb`.
`dbt_retail/profiles.yml` uses a project-root-relative path, so the documented
commands are run from the repository root on Windows or Linux.

## dbt model layers

- **Raw:** Explicitly typed replacements of the four Activity 03 Parquet
  datasets in DuckDB schema `raw`.
- **Staging:** One typed view per source table; dates are `DATE` and money is
  `DECIMAL(18,2)`.
- **Intermediate:** Enriched sales and returns. Each lookup is many-to-one on a
  validated unique key. Returns obtain customer/product keys and the original
  transaction date through the unique sale identifier.
- **Dimensions:** Current-state customer and product dimensions plus a
  continuous date dimension spanning all observed sale and return dates.
  Customer/product natural keys are used as stable dimension keys.
- **Facts:** `fact_sales` has one row per sale; `fact_returns` has one row per
  return. Both use the same customer/product keys. Refund facts retain both the
  return event date and original sale date.
- **Analytics:** Summary, monthly, regional, and product models aggregate
  sales and returns independently before combining measures.

Customer and product dimensions are Type 1. This static baseline has no source
history or effective-dated attribute snapshots, so Type 2 versions would be
fabricated historical states rather than preserved data.

## Revenue date semantics

Sales gross revenue and quantity are transaction-date metrics. Refund totals
and return quantities are return-date event metrics. The monthly model has a
`reporting_basis` column and separate rows for the two date streams; its
transaction-date return rate is a sale-cohort ratio. Lifetime net revenue is
the total gross revenue less total refunds across the complete source window,
not a per-month allocation.

## Validation and delivery

dbt schema and singular tests check key uniqueness, required values,
relationships, record counts, date and quantity constraints, calculations,
join grain, baseline reconciliation, and date-dimension coverage.
`scripts/verify_warehouse.py` independently checks source/fact/dimension counts,
keys, relationships, and baseline financial totals, then saves sanitized results
under `evidence/05_dbt_modelling/`.

`scripts/export_gold.py` exports only after it finds a successful dbt build
result. It writes the tested facts, dimensions, and marts as Parquet into
`data/gold/` and creates a manifest with schemas, counts, totals, and source
run provenance. The exports are for future Microsoft Fabric Lakehouse
integration; no cloud deployment is performed by Activity 04.

## Operational commands

Run from the repository root with the project environment active:

```powershell
python scripts/load_dbt_sources.py
dbt debug --project-dir dbt_retail --profiles-dir dbt_retail
dbt build --project-dir dbt_retail --profiles-dir dbt_retail
dbt docs generate --project-dir dbt_retail --profiles-dir dbt_retail
python scripts/verify_warehouse.py
python scripts/export_gold.py
python -m pytest
```

## Activity 05 orchestration and readiness

`python -m orchestration.pipeline` executes the existing source validation,
ingestion, DuckDB load, dbt build/tests, warehouse reconciliation, and Gold
export components sequentially. The orchestrator calls these existing
components rather than implementing a second version of their business rules.
It uses the project virtual environment and repository-relative paths, and
does not regenerate source datasets during normal execution.

Each pipeline run has a UUID and a structured report under
`evidence/07_orchestration/runs/`, including task timing, attempts, errors,
source/output counts, and financial reconciliation. Failures stop dependent
tasks, return a non-zero command status, and produce a local JSON alert under
`evidence/07_orchestration/alerts/`. Alerts are not externally delivered.
Retryable failures use at most three attempts with exponential backoff;
validation and schema failures are terminal. Task timeouts can be overridden
using repeated `--timeout TASK=SECONDS` options. An exclusive lock prevents
overlapping runs; stale locks require operator inspection rather than
automatic deletion.

Gold files are first written to a run-specific staging directory. Their
dataset set, schemas, record counts, source run ID, and financial totals are
checked against ingestion and warehouse evidence. The readiness manifest is
removed before replacing the published data and is published last, only after
all checks pass. Therefore a partial publication has no readiness manifest.
An earlier successful Gold export remains the last ready set if a failure
occurs before publication begins.

`evidence/07_orchestration/idempotency_verification.json` records the actual
comparison of two consecutive runs over unchanged synthetic sources,
including logical contents of all nine Gold datasets, key uniqueness, counts,
and baseline financial totals.

See [RUNBOOK.md](RUNBOOK.md) for execution, failure investigation, safe reruns,
and recovery steps.

## Activity 06 local-to-Fabric integration

`scripts/prepare_fabric_upload.py` packages only inputs tied to a successful
Data Engineering orchestration report and its published Gold manifest. It
copies the original sales CSV byte-for-byte, exports the original SQLite
customers/products/returns values to Bronze CSV, copies the four validated
Activity 03 Parquet files as Silver references, and copies the nine existing
dbt Gold Parquet exports without rebuilding or recalculating the dbt models.
The package is written to `data/fabric_upload/`; the sanitized manifest is
also recorded at `evidence/06_fabric_medallion/fabric_upload_manifest.json`.
The generated upload directory is excluded from Git.

The integration manifest records the source orchestration and ingestion run
IDs, file hashes, counts, schemas, source-to-output mappings, synthetic-data
classification, and independently calculated Bronze/Silver/Gold financial
reconciliation. Packaging stops if run provenance, row counts, schemas, or
the gross revenue/refund/net revenue baseline do not match.

The PySpark sources in `fabric/notebooks/` are intended for execution inside
Microsoft Fabric notebooks. They load `Files/retailiq/bronze/`,
`Files/retailiq/silver_reference/`, and `Files/retailiq/gold/`; validate and
quarantine Silver records; compare accepted Silver records with the local
reference; validate dbt Gold facts and dimensions against Silver; and only
then publish Delta tables. Financial transformations use Spark
`DecimalType`. Table names are flat and prefixed (`bronze_`, `silver_`,
`gold_`) to work with schema-enabled and non-schema-enabled Lakehouses.
Notebook writes use unqualified Spark table names in the Lakehouse default
namespace; when querying a schema-enabled Lakehouse through its SQL endpoint,
qualify those tables with `dbo.` (for example, `dbo.gold_fact_sales`).

Local preparation is automated, but the initial OneLake upload is manual.
Fabric notebook execution, cloud pipeline orchestration, and deployment have
not been implemented or verified by this activity.

## Activity 12 local RAG assistant

`data/knowledge_base/` contains 20 synthetic demonstration-policy and
project-definition documents. `scripts/build_knowledge_base.py` additionally
creates financial-summary and regional-performance Markdown references only
from Gold Parquet files whose manifest maps to a completed orchestration run
with passed reconciliation. Each generated reference records its Gold source
table, SHA-256 snapshot fingerprint, generation time, and source pipeline run
ID. Unchanged source snapshots keep their existing document text and reuse
their embeddings.

The `ai_assistant/rag/` package separates configuration, Markdown loading and
section-aware chunks, local ONNX all-MiniLM-L6-v2 embedding, persistent
Chroma storage, cosine-distance retrieval, structured schemas, deterministic
query routing, optional Gemini answer generation, citation/security checks,
and offline evaluation. `retailiq_knowledge` uses cosine distance and is
persisted under `data/vector_db/`, which is excluded from Git. Stable chunk
IDs include the document identity, section, and content fingerprint.
Unchanged chunks are not re-embedded; changed and deleted content is removed
from the collection during synchronization.

The assistant sends exact supported numerical intents to the existing NLQA
approved query catalog and reuses its read-only DuckDB execution. Other
analytical questions without an independently defined mapping abstain. For
knowledge answers, offline mode returns cited excerpts; optional Gemini mode
receives retrieved text only as untrusted evidence and must return Pydantic
validated citations from those chunks. Insufficient evidence causes
abstention. Similarity distance is not interpreted as answer confidence.

The fixed retrieval evaluation includes answerable, unanswerable, and
adversarial cases, measures Hit Rate@3, Recall@3, Mean Reciprocal Rank,
latency, citation validity, and abstention behavior, and writes JSON/CSV
evidence under `evidence/12_rag_pipeline/`. Its initial proposed Hit Rate@3
target is 80%, not a claimed result.

This local assistant does not inherit Fabric semantic-model row-level
security. It is not production-secured; do not use it with real customer data
or represent it as a production-authorized assistant.

## Activity 14 local observability

Both `RAGAssistant` and `BusinessQA` assign request-scoped UUID trace IDs and
measure the stages they actually execute: input validation, security checks,
query routing, document retrieval, LLM generation, SQL execution, and response
validation. Non-applicable stages are marked `skipped`; failed stages retain
their measured duration and failure status. The observation adapters in
`monitoring/assistant.py` reuse these assistant interfaces and append
sanitized JSONL records under `data/monitoring/`.

Operational records contain UTC timestamps, trace IDs, route/mode/status,
durations, retrieved/citation counts, available token counts, retries, safe
error categories, security-rejection flags, and a traffic category. Raw
questions, credential values, and environment-variable contents are not
persisted. The local log is excluded from Git. Offline requests, live LLM
requests, mocked probes, and development-test traffic use distinct labels.

Cost estimates are calculated only for live requests when prompt and candidate
token counts are present and an exact model match exists in the operator's
`RETAILIQ_TOKEN_PRICES_JSON` configuration. Rates are expressed as USD per
million tokens and require an explicit `verified: true` operator attestation.
There are no embedded price assumptions; missing usage or pricing remains
unavailable. The dashboard aggregates only records actually present in the
selected JSONL file and handles empty or partially populated logs.

Run `scripts/generate_monitoring_traffic.py` to make five actual offline
assistant requests spanning knowledge, approved SQL, unsupported, and
adversarial cases. The report under `evidence/14_observability/` contains the
actual responses and observed timings. Launch the local dashboard with
`uv run streamlit run apps/retailiq_monitor.py`. Its assistant tab defaults to
offline execution; Gemini mode is optional. This monitoring implementation
has no external exporter or alert delivery and does not add Fabric RLS to the
local assistant.

## Integrated project view

```mermaid
flowchart LR
    CSV[synthetic sales CSV] --> ING[Python ingestion and validation]
    SQLITE[synthetic operations SQLite] --> ING
    ING --> SILVER[validated local Parquet]
    SILVER --> LOAD[DuckDB raw sources]
    LOAD --> DBT[dbt staging, intermediate, facts, dimensions and marts]
    DBT --> GOLD[validated Gold Parquet and manifest]
    GOLD --> FABRIC[manual OneLake package and Fabric notebook sources]
    GOLD --> NLQA[approved query catalog and read-only DuckDB]
    KNOWLEDGE[synthetic Markdown policies and project definitions] --> CHROMA[local Chroma and MiniLM embeddings]
    CHROMA --> RAG[offline cited RAG; optional Gemini prose]
    NLQA --> ASSISTANT[local assistant and routing]
    RAG --> ASSISTANT
    ASSISTANT --> LOGS[sanitized JSONL monitoring]
    LOGS --> DASH[local Streamlit dashboard]
    CI[GitHub Actions workflow] --> TESTS[Ruff, pytest, ETL/dbt, offline AI and RAG]
    TESTS --> IMAGE[Docker image and offline smoke validation]
```

The diagram distinguishes local artifacts from external services: Fabric
notebook code and the prepared OneLake package exist locally, but cloud
execution and Power BI publication require separate manual verification.
The local assistant does not inherit Fabric RLS.

## Activities 16–21: CI and submission readiness

`.github/workflows/ci.yml` defines pull-request, `main` push, and manual
triggers. It uses Linux, Python 3.12, pinned uv, the committed lockfile, and
local synthetic data. Gates cover Ruff, pytest/JUnit, ingestion and
orchestration (including dbt and reconciliation), offline RAG and AI
acceptance, and a Docker health/smoke/persistence cycle. It uses no Gemini or
Fabric credentials and uploads test/evaluation reports even when a prior step
fails. No remote GitHub Actions run is claimed until a repository remote and a
hosted run exist.

`scripts/final_validation.py` independently checks current source schemas and
business rules, Silver/Gold files, DuckDB reconciliation, transaction-date
versus return-date reporting, ingestion/orchestration and dbt results,
idempotency evidence, approved read-only NLQA templates, offline evaluation
reports, CI configuration, and Git tracking hygiene. Its JSON and Markdown
reports preserve `PASS`, `FAIL`, `BLOCKED`, `NOT_VERIFIED`, and
`NOT_APPLICABLE` separately. It also regenerates the evidence index and CSV
manifest. Cloud-only and user-identity checks are not inferred from local
source code.
