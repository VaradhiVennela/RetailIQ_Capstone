# RetailIQ testing and results

**Validation date:** 2026-12-20  
**Scope:** Local, synthetic-data validation only. Live Gemini, Microsoft Fabric,
Power BI, and hosted GitHub Actions were not invoked.

## Current execution results

| Check | Actual result |
| --- | --- |
| Full pytest suite | **109 passed**, 0 failed, 0 errors; `evidence/19_final_validation/pytest-junit.xml` |
| Ruff | **Passed**; `evidence/19_final_validation/ruff-output.txt` |
| Orchestration | **Completed**, run `15eeebdd-813d-4c50-8254-150c330b0f5b` |
| dbt | 15 models and 100 tests passed |
| Source data | 5,000 sales, 250 customers, 100 products, and 500 returns; 5,850 records |
| Gold exports | 9 datasets, 6,345 total rows |
| Financial reconciliation | Gross revenue `6756895.91`; refunds `424108.86`; net revenue `6332787.05` |
| Final local validator | 15 checks passed; 0 required local failures |

The final validator's overall readiness is **BLOCKED**, not PASS: local gates
passed, but two external checks are blocked and four are not verified. See
`evidence/19_final_validation/final_validation.json` for each check and its
evidence references.

## Offline and mocked AI evaluations

| Evaluation | Actual result |
| --- | --- |
| RAG retrieval | 26 cases; Hit Rate@3 `1.0` (target `0.8`), Recall@3 `1.0`, MRR `0.8864`, citation validity `1.0`, expected abstention accuracy `1.0`; 38 indexed chunks |
| RAG latency | Mean `51.897 ms`; median `36.486 ms`; mean retrieval latency `54.664 ms` |
| Offline integrated AI | 40 cases; Hit Rate@3 `1.0`, Recall@3 `1.0`, MRR `0.875`, numerical accuracy `10/10`, citation validity `1.0`, unsupported abstention accuracy `5/5`, security rejection `5/5`, unauthorized database modifications `0` |
| Offline AI latency | Mean `54.021 ms`; median `36.298 ms`; P95 `185.734 ms` |
| Mocked security/reliability probes | 17/17 passed |

These are results for the fixed local evaluation datasets, not guarantees of
general answer correctness. No live LLM requests were made. The persisted
NLQA baseline and enhanced reports each contain 0 answered cases because
Gemini requests were blocked by provider errors and quota; no live accuracy
score is claimed.

## Final validation statuses

- **Blocked:** Effective regional user-level RLS (SSO prevented verification)
  and live Gemini baseline/enhanced evaluation.
- **Not verified:** Fabric cloud execution and Delta publication, Power BI
  report/visuals, Activity 17 performance benchmark, and hosted GitHub Actions.
- **Not applicable:** Verified API cost; no live usage and verified pricing
  configuration were available, so cost remains unavailable rather than zero.
- **Passed locally:** Synthetic source and financial checks, Silver/Gold schemas
  and counts, DuckDB date-basis reconciliation, ingestion/orchestration/dbt,
  idempotency, NLQA read-only controls, offline evaluations, local package and
  monitoring evidence, Docker evidence review, Git hygiene, pytest, and Ruff.

## Docker evidence provenance

The Docker image build, health endpoint, container smoke tests, and persistence
across restart were observed during the preceding Activity 15 execution in
this conversation. Those results are recorded in
`evidence/14_docker_deployment/container_validation_reused.json` and reused
here. Docker was **not** rebuilt or restarted during this final validation;
the original command stdout was not separately persisted.

## Workflow validation and repository readiness

The CI workflow is configured in `.github/workflows/ci.yml`; its YAML was
parsed locally. `actionlint` was unavailable, and no hosted Actions run was
attempted. No Git remote is configured. The final evidence index and CSV
manifest are `evidence/EVIDENCE_INDEX.md` and
`evidence/evidence_manifest.csv`. They inventory both verified artifacts and
missing/manual evidence; file presence does not establish reviewer sign-off.
