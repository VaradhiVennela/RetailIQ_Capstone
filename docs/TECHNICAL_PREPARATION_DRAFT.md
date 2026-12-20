# RetailIQ technical preparation — draft

This is a study aid, not a certification or reviewer approval. Verify
implementation-specific values against current code and reports before a
presentation.

## Activity-wise implementation map

| Area | Main implementation |
| --- | --- |
| Project and synthetic sources | `pyproject.toml`, `uv.lock`, `scripts/generate_data.py` |
| Ingestion and data quality | `ingestion/`, `tests/test_ingestion.py`, `tests/test_validation.py` |
| Warehouse and dbt | `scripts/load_dbt_sources.py`, `dbt_retail/models/`, `scripts/verify_warehouse.py` |
| Orchestration | `orchestration/`, `evidence/07_orchestration/` |
| Fabric preparation | `scripts/prepare_fabric_upload.py`, `fabric/notebooks/` |
| NLQA | `ai_assistant/nlqa/`, `evaluation/nlqa_questions.json` |
| RAG | `ai_assistant/rag/`, `data/knowledge_base/`, `scripts/ingest_rag.py` |
| AI evaluation | `ai_assistant/ai_evaluation/`, `scripts/run_ai_evaluation.py` |
| Monitoring | `monitoring/`, `apps/retailiq_monitor.py` |
| Docker and CI | `Dockerfile`, `compose.yaml`, `.github/workflows/ci.yml` |
| Final reports | `scripts/final_validation.py`, `evidence/19_final_validation/` |

## Architecture and data-engineering concepts

- **Synthetic sources:** A fixed random seed makes source generation
  reproducible. Monetary values use decimal arithmetic; generated identities
  are fictional.
- **Quality and quarantine:** Validate required fields, keys, dates,
  quantities, relationships, and monetary arithmetic before accepting
  dependent records. A rejected record is counted once even if multiple rules
  fail.
- **ETL and idempotency:** Replace staged outputs rather than append on rerun.
  Orchestration uses dependency order, bounded retries, timeouts, an exclusive
  lock, run IDs, staged Gold publication, and a manifest readiness marker.
- **dbt:** Staging applies explicit types; intermediate models enrich facts;
  dimensions, facts, and marts have tested grains and relationships. SCD Type 1
  is appropriate to the static source because historical attribute snapshots
  are not available.
- **Currency:** `DECIMAL(18,2)` retains exact money. Avoid binary floating
  point for reconciliation.
- **Date semantics:** Gross sales use transaction date; refunds use return
  event date. The monthly mart separates these bases. Lifetime net revenue is
  not allocated to individual months.
- **Fabric medallion:** The local package and PySpark source define Bronze,
  Silver/quarantine, and Gold steps. They require a Fabric Lakehouse and have
  not been represented as executed cloud jobs.

## BI and governance

The local Gold model is documented as a five-table star schema with a date
dimension, customer and product dimensions, and sales/return facts. The
repository contains dbt and NLQA business metrics; the actual published
Fabric semantic-model name, relationship diagram, fifteen DAX measures, Power
BI report name, and visuals still require manual verification against tenant
exports/screenshots.

Regional filter behavior is not equivalent to identity-aware RLS. SSO blocked
native user-level verification. The local assistant does not inherit Fabric
RLS. Do not claim security enforcement or expose this demonstration to real
customer data.

## NLQA, RAG, and evaluation

- Gemini query selection returns an allowlisted query ID and string parameters,
  not SQL. The selected template is validated and executed with parameters
  against read-only DuckDB.
- RAG uses local all-MiniLM-L6-v2 embeddings and a persistent Chroma
  collection. Offline answers are cited excerpts, not LLM-authored prose.
- Gemini generation is optional and may time out, return malformed data, be
  quota-blocked, or use an unavailable model. Incomplete evaluations remain
  incomplete.
- Hit Rate@3, Recall@3, MRR, numeric accuracy, citation checks, abstention,
  security rejection, and latency are measured against fixed synthetic
  datasets. Passing a small evaluation is not a general guarantee.
- Prompt injection is treated as an adversarial risk. Retrieved content is
  untrusted, citations are validated, and unsupported or unsafe requests
  should abstain or be blocked.

## Docker and CI

The image uses Python 3.12, pinned uv, `uv.lock`, a non-root account,
read-only analytical binds, and persistent volumes for monitoring/Chroma. The
first image build downloads dependencies and the Linux ONNX model. CI is
designed to run offline evaluations without Gemini/Fabric credentials, then
build and smoke-test the container. A local workflow file is not proof of a
successful hosted GitHub Actions run.

## Actual errors and resolutions

- `ERR-003`: direct pytest launcher omitted the repository import path;
  `python -m pytest` was used and passed.
- `ERR-007`: Gold export did not recognize dbt 1.12's `success` status; the
  success gate was corrected and verified.
- `ERR-010`: orchestration wrote `pipeline_run_id` while the audit writer
  expected `run_id`; the report writer was aligned with the actual schema.
- `ERR-013`: Arrow exception handling referenced the wrong module; the
  top-level PyArrow exception was used.
- `ERR-018`: the live NLQA evaluator hung on an HTTPS request. Bounded timeout
  and transient retries, per-question checkpoints, resume, and interruption
  handling were added and tested; no live availability is claimed.
- `ERR-020`: Gemini daily quota responses were retried as if transient.
  Structured quota details now stop the evaluation, retain partial results,
  record retry delay, and leave remaining questions not evaluated.
- Docker build: root-owned uv cache blocked the non-root model warmup; cache
  ownership was corrected. A Dockerfile frontend registry timeout was avoided
  by removing the remote syntax-directive dependency. The image and restart
  smoke test were subsequently observed passing; reused evidence is identified
  in the final report rather than rerun.
- A model-not-found 404 was reported for `gemini-2.5-flash-lite`; the selected
  model must be configured with a model available to the user's API project.
  No live Gemini test was repeated to validate a replacement model.

## Viva practice questions

1. **Why use a star schema?** It provides a clear fact grain and dimensions for
   analytical filtering while reducing duplicated descriptive attributes.
2. **Why are sales and returns separate facts?** They have different event
   dates and event grains; combining them prematurely risks fanout and
   misattributed revenue.
3. **Why keep return-date and sale-date reporting separate?** Refunds belong to
   the date they occurred; shifting them to the sale month changes event
   reporting.
4. **Why use Decimal?** Exact cents are needed for gross/refund reconciliation;
   binary floating point may introduce rounding error.
5. **How is a return validated?** Its sale must be accepted, its quantity
   positive and no greater than the purchased quantity, its date no earlier
   than the sale, and its refund equal to returned quantity times original
   sale price.
6. **How does idempotency work?** Deterministic replacement and logical
   content comparison prevent duplicate append-only outputs.
7. **Does Gemini generate SQL?** No. It selects a known query ID and
   parameters; static SQL is validated and executed read-only.
8. **What does Hit Rate@3 measure?** Whether at least one independently
   relevant source appears in the first three retrieved results; it is not
   answer correctness probability.
9. **Does the local app enforce Fabric RLS?** No. It does not inherit Fabric
   RLS, and actual user-level verification was blocked by SSO.
10. **What is still unverified?** Fabric cloud execution, effective RLS,
    actual Power BI report visuals/export, performance benchmark evidence,
    and hosted GitHub Actions success.

Consult the current machine-readable reports for measured test counts, model
test totals, retrieval/AI metrics, and exact financial amounts.
