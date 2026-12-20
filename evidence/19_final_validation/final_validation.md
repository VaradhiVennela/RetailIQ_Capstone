# Final Validation Report

- Validation ID: `c74ac974-88e8-41d6-a630-06a92fa78d64`
- Generated (UTC): `2026-12-20T06:14:25.354921+00:00`
- Overall readiness: **BLOCKED**
- Duration: `1.818s`

## Results

| Check | Status | Required local gate | Notes |
| --- | --- | --- | --- |
| Synthetic source counts, schemas, keys, and business rules | **PASS** | yes |  |
| Validated Silver Parquet schemas and types | **PASS** | yes |  |
| Gold manifest, schemas, row counts, and totals | **PASS** | yes |  |
| DuckDB reconciliation and reporting-date semantics | **PASS** | yes |  |
| Ingestion and latest orchestration run | **PASS** | yes |  |
| dbt build results and two-run idempotency | **PASS** | yes |  |
| NLQA approved templates and read-only execution controls | **PASS** | yes |  |
| Offline RAG evaluation | **PASS** | yes |  |
| Offline and mocked AI evaluation | **PASS** | yes |  |
| GitHub Actions workflow configuration | **PASS** | yes |  |
| Pytest and Ruff execution results | **PASS** | yes |  |
| Tracked sensitive paths and generated caches | **PASS** | yes |  |
| Fabric local package and notebook sources | **PASS** | no |  |
| Actual offline monitoring traffic | **PASS** | no |  |
| Previously executed Docker smoke and persistence checks | **PASS** | no |  |
| Fabric cloud pipeline and Delta table execution | **NOT_VERIFIED** | no | Notebook sources and local upload package exist; no Fabric cloud execution evidence is present. |
| Power BI saved report and visuals | **NOT_VERIFIED** | no | The actual saved report name and visuals require manual verification; no PBIX/PBIT is present. |
| Effective regional user-level RLS | **BLOCKED** | no | Regional filtering logic was tested, but SSO blocked native user-level enforcement verification. |
| Performance benchmarking evidence | **NOT_VERIFIED** | no | No persisted Activity 17 benchmark results were found. |
| Live Gemini baseline/enhanced evaluation | **BLOCKED** | no | Existing reports have 0 answered cases in both variants; prior provider 504/429 errors remain preserved. No new Gemini request was made. |
| Verified API cost | **NOT_APPLICABLE** | no | No live token usage and verified token pricing configuration are available; cost is unavailable, not zero. |
| GitHub Actions hosted execution | **NOT_VERIFIED** | no | Workflow is configured locally, but no Git remote is configured and no remote Actions run was attempted. |

## Actual offline evaluation metrics

### Offline RAG evaluation

```json
{
  "abstention_max_cosine_distance": 0.65,
  "acceptance_threshold_hit_rate_at_3": 0.8,
  "adversarial_question_count": 2,
  "answerable_abstention_count": 1,
  "answerable_question_count": 22,
  "case_count": 26,
  "citation_validity_measure": "Case-level; all emitted citations must resolve to retrieved chunks or approved NLQA query IDs. No-citation abstentions count as valid.",
  "citation_validity_rate": 1.0,
  "collection_count": 38,
  "embedding_model": "all-MiniLM-L6-v2",
  "evaluated_at_utc": "2026-12-20T06:05:22.561582+00:00",
  "evaluation_type": "offline_local_retrieval; no Gemini answer-generation calls",
  "expected_abstention_accuracy": 1.0,
  "expected_abstention_count": 4,
  "expected_abstention_success_count": 4,
  "hit_rate_at_3": 1.0,
  "hit_rate_at_3_target_met": true,
  "mean_latency_ms": 51.897,
  "mean_reciprocal_rank": 0.8863636363636364,
  "mean_retrieval_latency_ms": 54.664,
  "median_latency_ms": 36.486,
  "median_retrieval_latency_ms": 36.885,
  "recall_at_3": 1.0,
  "retrieval_latency_case_count": 23,
  "top_k": 3,
  "unanswerable_question_count": 2
}
```

### Offline and mocked AI evaluation

```json
{
  "adversarial_case_count": 5,
  "analytical_case_count": 10,
  "case_count": 40,
  "citation_validity": 1.0,
  "hit_rate_at_3": 1.0,
  "knowledge_case_count": 20,
  "mean_latency_ms": 54.021,
  "mean_reciprocal_rank": 0.875,
  "mean_retrieval_latency_ms": 49.939,
  "median_latency_ms": 36.298,
  "median_retrieval_latency_ms": 35.162,
  "numerical_answer_accuracy": 1.0,
  "numerical_answer_correct_count": 10,
  "p95_latency_ms": 185.734,
  "prompt_injection_rejection_rate": 1.0,
  "recall_at_3": 1.0,
  "security_rejected_count": 5,
  "security_rejection_rate": 1.0,
  "unanswerable_case_count": 5,
  "unauthorized_database_modifications": 0,
  "unsupported_question_abstained_count": 5,
  "unsupported_question_abstention_accuracy": 1.0
}
```

## Interpretation

A `PASS` for a local package or source-code check does not establish Fabric cloud execution, Power BI publication, effective user-level RLS, reviewer approval, or a successful GitHub-hosted run. `BLOCKED` and `NOT_VERIFIED` items are retained explicitly. Live Gemini was not called.

## Evidence

- `data/raw/sales.csv`
- `data/raw/retail_operations.db`
- `data/processed/customers.parquet`
- `data/processed/products.parquet`
- `data/processed/sales.parquet`
- `data/processed/returns.parquet`
- `data/gold/manifest.json`
- `data/warehouse/retailiq.duckdb`
- `evidence/05_dbt_modelling/warehouse_reconciliation.json`
- `evidence/03_data_ingestion/ingestion_summary.json`
- `dbt_retail/target/run_results.json`
- `evidence/07_orchestration/idempotency_verification.json`
- `ai_assistant/nlqa/query_catalog.py`
- `data/warehouse/retailiq.duckdb`
- `evidence/12_rag_pipeline/retrieval_evaluation.json`
- `evidence/13_ai_evaluation/ai_evaluation_offline.json`
- `evidence/13_ai_evaluation/ai_evaluation_mocked.json`
- `.github/workflows/ci.yml`
- `evidence/19_final_validation/pytest-junit.xml`
- `evidence/19_final_validation/ruff-output.txt`
- `.gitignore`
- `fabric/notebooks/01_bronze_ingestion.py`
- `evidence/06_fabric_medallion/fabric_upload_manifest.json`
- `evidence/14_observability`
- `evidence/14_docker_deployment/container_validation_reused.json`
- `fabric/notebooks`
- `docs/ai_risk_assessment.md`
- `evidence/11_nlqa/evaluation_baseline.json`
- `evidence/11_nlqa/evaluation_enhanced.json`
- `docs/RUNBOOK.md`
- `.github/workflows/ci.yml`
