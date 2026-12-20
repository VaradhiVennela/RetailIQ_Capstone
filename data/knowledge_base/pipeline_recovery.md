# Pipeline recovery

The local orchestrator runs source availability checks, ingestion and
validation, DuckDB source loading, dbt build/tests, warehouse reconciliation,
Gold export, and final audit in dependency order. A required failure stops
downstream tasks and exits non-zero.

Each run writes a report under `evidence/07_orchestration/runs/`; failures
also create a local JSON alert under `evidence/07_orchestration/alerts/`.
These alerts are not externally delivered. The project uses a lock to avoid
overlapping executions and bounded retries for retryable failures.

For recovery, inspect the run ID, failed task, attempts, and error messages;
repair the underlying issue; confirm no process is active before removing a
stale lock; then rerun the documented pipeline command. Do not regenerate or
manually change source datasets as part of a routine rerun. A successful Gold
manifest is published only after the required checks pass.
