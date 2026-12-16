"""Run locking, staged Gold validation/publication, and audit persistence."""

import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
from pyarrow import parquet

from ingestion.config import BASELINE_COUNTS, BASELINE_TOTALS
from orchestration.config import OrchestrationConfig
from orchestration.retry import TaskFailure

GOLD_DATASET_NAMES = (
    "dim_customer",
    "dim_product",
    "dim_date",
    "fact_sales",
    "fact_returns",
    "mart_revenue_summary",
    "mart_monthly_sales",
    "mart_regional_sales",
    "mart_product_performance",
)

GOLD_RECORD_COUNTS = {
    "dim_customer": BASELINE_COUNTS["customers"],
    "dim_product": BASELINE_COUNTS["products"],
    "fact_sales": BASELINE_COUNTS["sales"],
    "fact_returns": BASELINE_COUNTS["returns"],
    "mart_revenue_summary": 1,
    "mart_monthly_sales": 24,
    "mart_regional_sales": 5,
    "mart_product_performance": BASELINE_COUNTS["products"],
}


@contextmanager
def acquire_run_lock(config: OrchestrationConfig, run_id: str) -> Iterator[None]:
    """Acquire an exclusive lock file; stale locks require explicit inspection."""
    path = config.lock_path
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {
            "pipeline_run_id": run_id,
            "pid": os.getpid(),
            "created_at_utc": datetime.now(UTC).isoformat(),
        }
    )
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise TaskFailure(
            f"Another orchestration run holds {path}; inspect the lock before retrying.",
            retryable=False,
        ) from error
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
            lock_file.write(payload)
        yield
    finally:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _read_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise TaskFailure(f"Required {label} is missing: {path}", retryable=False)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise TaskFailure(
            f"Required {label} is invalid JSON: {path}: {error}",
            retryable=False,
        ) from error


def _validate_staged_gold(
    config: OrchestrationConfig, run_id: str, staging_dir: Path
) -> dict[str, Any]:
    manifest_path = staging_dir / "manifest.json"
    manifest = _read_json(manifest_path, "staged Gold manifest")
    datasets = manifest.get("datasets")
    if not isinstance(datasets, dict) or set(datasets) != set(GOLD_DATASET_NAMES):
        raise TaskFailure(
            "Staged Gold manifest does not contain the complete expected dataset set.",
            retryable=False,
        )
    if manifest.get("pipeline_run_id") != run_id:
        raise TaskFailure(
            "Staged Gold manifest belongs to a different orchestration run.",
            retryable=False,
        )

    ingestion_summary = _read_json(
        config.root / "evidence" / "03_data_ingestion" / "ingestion_summary.json",
        "ingestion summary",
    )
    reconciliation = _read_json(
        config.root
        / "evidence"
        / "05_dbt_modelling"
        / "warehouse_reconciliation.json",
        "warehouse reconciliation",
    )
    if ingestion_summary.get("pipeline_status") != "completed":
        raise TaskFailure(
            "Ingestion did not complete cleanly; refusing Gold publication.",
            retryable=False,
        )
    if (
        ingestion_summary.get("source_counts") != BASELINE_COUNTS
        or ingestion_summary.get("baseline_reconciliation", {}).get("matches") is not True
    ):
        raise TaskFailure(
            "Ingestion counts or financial totals do not match the clean synthetic baseline.",
            retryable=False,
        )
    if reconciliation.get("pipeline_status") != "passed":
        raise TaskFailure(
            "Warehouse reconciliation did not pass; refusing Gold publication.",
            retryable=False,
        )
    if ingestion_summary.get("run_id") != manifest.get("source_run_id"):
        raise TaskFailure(
            "Gold manifest source run ID does not match the current ingestion run.",
            retryable=False,
        )
    if reconciliation.get("financial_totals") != BASELINE_TOTALS:
        raise TaskFailure(
            "Warehouse financial totals do not match the synthetic baseline.",
            retryable=False,
        )
    if reconciliation.get("source_run_id") != ingestion_summary.get("run_id"):
        raise TaskFailure(
            "Warehouse reconciliation does not correspond to the current source run.",
            retryable=False,
        )
    if manifest.get("financial_totals") != BASELINE_TOTALS:
        raise TaskFailure(
            "Gold financial totals do not match the synthetic baseline.",
            retryable=False,
        )

    record_counts: dict[str, int] = {}
    expected_date_count = reconciliation.get("counts", {}).get("dim_date")
    if not isinstance(expected_date_count, int) or expected_date_count <= 0:
        raise TaskFailure(
            "Warehouse reconciliation has no valid date dimension count.",
            retryable=False,
        )
    expected_counts = {
        **GOLD_RECORD_COUNTS,
        "dim_date": expected_date_count,
    }
    for name, expected_count in expected_counts.items():
        metadata = datasets[name]
        stage_file = staging_dir / f"{name}.parquet"
        if not stage_file.is_file():
            raise TaskFailure(
                f"Staged Gold dataset is missing: {stage_file}", retryable=False
            )
        try:
            parquet_file = parquet.ParquetFile(stage_file)
        except (OSError, pa.ArrowException) as error:
            raise TaskFailure(
                f"Staged Gold dataset is unreadable: {stage_file}: {error}",
                retryable=False,
            ) from error
        actual_count = parquet_file.metadata.num_rows
        if metadata.get("record_count") != expected_count or actual_count != expected_count:
            raise TaskFailure(
                f"Staged {name} row count is {actual_count}; expected {expected_count}.",
                retryable=False,
            )
        manifest_path_value = Path(metadata.get("path", ""))
        expected_path = Path("data") / "gold" / f"{name}.parquet"
        if manifest_path_value != expected_path:
            raise TaskFailure(
                f"Staged manifest has an invalid published path for {name}.",
                retryable=False,
            )
        if not metadata.get("schema") or [
            field.name for field in parquet_file.schema_arrow
        ] != [column.get("name") for column in metadata["schema"]]:
            raise TaskFailure(
                f"Staged {name} physical schema does not match its manifest.",
                retryable=False,
            )
        record_counts[name] = actual_count

    return {
        "record_counts": record_counts,
        "financial_totals": manifest["financial_totals"],
        "source_run_id": manifest["source_run_id"],
        "dbt_invocation_id": manifest.get("dbt_invocation_id"),
    }


def publish_staged_gold(
    config: OrchestrationConfig,
    *,
    run_id: str,
    staging_dir: Path,
) -> dict[str, Any]:
    """Publish data files first and readiness manifest last, after validation."""
    validated = _validate_staged_gold(config, run_id, staging_dir)
    gold_dir = config.gold_dir
    gold_dir.mkdir(parents=True, exist_ok=True)
    ready_manifest = gold_dir / "manifest.json"

    # The manifest is the readiness marker; remove it before replacing any data.
    if ready_manifest.exists():
        ready_manifest.unlink()
    for name in GOLD_DATASET_NAMES:
        os.replace(staging_dir / f"{name}.parquet", gold_dir / f"{name}.parquet")
    os.replace(staging_dir / "manifest.json", ready_manifest)
    return {
        **validated,
        "manifest_path": ready_manifest.relative_to(config.root).as_posix(),
        "manifest_published": True,
    }


def cleanup_staging(config: OrchestrationConfig, staging_dir: Path) -> None:
    """Remove only the run-specific staging directory under data/gold."""
    gold_dir = config.gold_dir.resolve()
    staging_dir = staging_dir.resolve()
    if (
        staging_dir.parent == gold_dir
        and staging_dir.name.startswith(".orchestration-staging-")
        and staging_dir.exists()
    ):
        shutil.rmtree(staging_dir)


def write_run_report(
    config: OrchestrationConfig, report: dict[str, Any]
) -> Path:
    """Persist one atomic JSON audit record per orchestration run."""
    directory = config.orchestration_evidence_dir / "runs"
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = report["started_at_utc"]
    stamp = timestamp.replace("-", "").replace(":", "").replace(".", "")
    path = directory / f"{stamp}_{report['pipeline_run_id']}.json"
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return path
