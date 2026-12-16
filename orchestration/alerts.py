"""Structured local pipeline failure alerts."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from orchestration.config import OrchestrationConfig

RECOMMENDATIONS = {
    "source_availability": (
        "Check that the synthetic sales CSV and retail SQLite database exist "
        "at the configured data/raw paths and are readable."
    ),
    "ingestion": (
        "Inspect the Activity 03 run report and quarantine. Correct the source "
        "or validation issue; orchestration does not regenerate source data."
    ),
    "duckdb_load": (
        "Check validated Parquet files, DuckDB file permissions, and whether "
        "another process holds the warehouse lock; retry only after recovery."
    ),
    "dbt_build": (
        "Review dbt output and test failures, then correct the model or source "
        "issue before rerunning."
    ),
    "warehouse_reconciliation": (
        "Inspect evidence/05_dbt_modelling/warehouse_reconciliation.json and "
        "compare source, fact, dimension, key, and baseline financial values."
    ),
    "gold_export": (
        "Inspect the run-specific staging folder and disk permissions. The "
        "published readiness manifest is withheld until a successful rerun."
    ),
    "final_audit": (
        "Inspect the run report and publication state. If no ready manifest "
        "exists, rerun only after the underlying audit or filesystem issue is fixed."
    ),
    "pipeline_lock": (
        "Confirm no orchestration run is active. If the lock is stale, inspect "
        "its PID and remove only that lock file before a safe rerun."
    ),
}


def write_failure_alert(
    config: OrchestrationConfig,
    *,
    run_id: str,
    failed_task: str,
    error_message: str,
) -> Path:
    """Persist a local-only structured alert; no external delivery occurs."""
    directory = config.orchestration_evidence_dir / "alerts"
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).isoformat()
    stamp = timestamp.replace("-", "").replace(":", "").replace(".", "")
    path = directory / f"failure_{stamp}_{run_id}.json"
    payload: dict[str, Any] = {
        "alert_id": str(uuid4()),
        "created_at_utc": timestamp,
        "pipeline_run_id": run_id,
        "failed_task": failed_task,
        "error_message": error_message,
        "recommended_corrective_action": RECOMMENDATIONS.get(
            failed_task,
            "Review the run-specific audit report and correct the recorded failure.",
        ),
        "delivery": "local_only",
        "external_email_sent": False,
    }
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return path
