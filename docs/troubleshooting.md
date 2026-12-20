# RetailIQ troubleshooting

Run commands from the repository root with the project environment:

```powershell
uv sync --locked --all-groups
uv run python -m pytest -q
uv run ruff check .
```

## Synthetic sources or pipeline fail

Check `data/raw/sales.csv` and `data/raw/retail_operations.db`. If they are
missing in a new checkout, recreate only the deterministic synthetic inputs:

```powershell
uv run python scripts/generate_data.py
uv run python -m orchestration.pipeline
```

Inspect `evidence/03_data_ingestion/ingestion_summary.json`,
`evidence/07_orchestration/runs/`, and
`evidence/05_dbt_modelling/warehouse_reconciliation.json`. Do not bypass
rejected-row checks or replace failures with assumed totals.

## RAG or offline evaluation fails

Ensure the synthetic knowledge documents exist and the Gold manifest identifies
a completed, reconciled export:

```powershell
uv run python scripts/build_knowledge_base.py
uv run python scripts/ingest_rag.py
uv run python scripts/evaluate_rag.py
uv run python scripts/run_ai_evaluation.py --mode offline
```

First-time local embeddings may require network access to cache Chroma's
public ONNX model. Gemini is not required for these offline commands. Read the
actual JSON/CSV evaluation output; do not infer a passing score from command
startup alone.

## Gemini evaluation is incomplete

Check `GEMINI_MODEL`, key availability, provider timeout/quota errors, and the
model-specific checkpoint under `evidence/11_nlqa/runs/`. Preserve partial
reports and resume only a matching configuration. Do not repeatedly call a
daily-quota-blocked API or claim a live score when questions were not answered.

## Docker health or volume errors

```powershell
docker compose ps
docker compose logs --no-color retailiq
curl.exe http://localhost:8501/_stcore/health
```

Build after correcting a missing validated Gold export or image dependency.
The container expects UID/GID 10001 to write only to its named volumes; do not
bind-mount the entire repository over `/app`. `docker compose down` retains
named volumes. Use `docker compose down -v` only when deleting monitoring and
vector state is intentional.

## GitHub Actions or Git readiness

The workflow requires a reachable GitHub repository with `main`. Inspect
uploaded JUnit and evaluation artifacts from a failed run. No remote Actions
result exists until the repository is connected and the workflow is triggered.
Run `git status --short` and inspect ignored/untracked paths before staging;
never force-add `.env`, credentials, generated caches, or local vector/log
data.
