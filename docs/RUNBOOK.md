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
