"""Adapters that invoke the existing RetailIQ components as pipeline tasks."""

import csv
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ingestion.config import BASELINE_COUNTS, TABLE_COLUMNS
from orchestration.audit import publish_staged_gold
from orchestration.config import TASK_ORDER, OrchestrationConfig
from orchestration.retry import TaskFailure


@dataclass(frozen=True)
class TaskContext:
    config: OrchestrationConfig
    run_id: str
    staging_dir: Path


TaskAction = Callable[[TaskContext, float], dict[str, Any]]


@dataclass(frozen=True)
class TaskSpec:
    name: str
    dependencies: tuple[str, ...]
    action: TaskAction


def _project_python(config: OrchestrationConfig) -> str:
    candidate = (
        config.root / ".venv" / "Scripts" / "python.exe"
        if os.name == "nt"
        else config.root / ".venv" / "bin" / "python"
    )
    return str(candidate) if candidate.is_file() else sys.executable


def _dbt_command(config: OrchestrationConfig) -> list[str]:
    candidates = (
        config.root / ".venv" / "Scripts" / "dbt.exe",
        config.root / ".venv" / "bin" / "dbt",
    )
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate)]
    return [sys.executable, "-m", "dbt"]


def _tail(value: str | bytes | None, limit: int = 3000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value[-limit:].strip()


def _retryable_command_error(message: str) -> bool:
    normalized = message.casefold()
    transient_markers = (
        "database is locked",
        "resource busy",
        "temporarily unavailable",
        "connection reset",
        "connection refused",
        "timed out",
        "timeout",
        "deadlock",
        "i/o error",
    )
    deterministic_markers = (
        "compilation error",
        "schema error",
        "validation error",
        "data test",
        "dbt test",
        "failure in test",
        "test failure",
        "failed test",
        "not_null",
        "unique_",
        "relationships_",
        "baseline reconciliation",
        "validation",
        "schema",
        "invalid",
        "valueerror",
        "filenotfounderror",
        "no such file",
        "no such table",
        "no such column",
        "module not found",
        "file not found",
    )
    if any(marker in normalized for marker in deterministic_markers):
        return False
    return any(marker in normalized for marker in transient_markers)


def _run_command(
    context: TaskContext,
    command: list[str],
    timeout_seconds: float,
) -> tuple[str, str]:
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"
    try:
        completed = subprocess.run(
            command,
            cwd=context.config.root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        details = "\n".join(
            part for part in (_tail(error.stdout), _tail(error.stderr)) if part
        )
        raise TaskFailure(
            f"Command exceeded timeout of {timeout_seconds:g}s: "
            f"{' '.join(command)}"
            + (f"\n{details}" if details else ""),
            retryable=True,
        ) from error
    except FileNotFoundError as error:
        raise TaskFailure(
            f"Required command or input was not found: {error}",
            retryable=False,
        ) from error
    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    if completed.returncode != 0:
        details = "\n".join(
            part for part in (_tail(stdout), _tail(stderr)) if part
        )
        message = (
            f"Command exited with status {completed.returncode}: "
            f"{' '.join(command)}"
            + (f"\n{details}" if details else "")
        )
        raise TaskFailure(
            message, retryable=_retryable_command_error(message)
        )
    return stdout, stderr


def _json_stdout(stdout: str, label: str) -> dict[str, Any]:
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise TaskFailure(
            f"{label} did not emit valid JSON output: {error}",
            retryable=False,
        ) from error
    if not isinstance(result, dict):
        raise TaskFailure(f"{label} returned an invalid result.", retryable=False)
    return result


def verify_source_availability(
    context: TaskContext, _timeout_seconds: float
) -> dict[str, Any]:
    """Check that the two synthetic source files are present and readable."""
    sales_path = context.config.root / "data" / "raw" / "sales.csv"
    database_path = context.config.root / "data" / "raw" / "retail_operations.db"
    for path in (sales_path, database_path):
        if not path.is_file() or path.stat().st_size == 0:
            raise TaskFailure(f"Required source is missing or empty: {path}", retryable=False)

    try:
        with sales_path.open("r", encoding="utf-8-sig", newline="") as source_file:
            header = next(csv.reader(source_file), [])
        if tuple(header) != TABLE_COLUMNS["sales"]:
            raise TaskFailure(
                f"Sales CSV schema does not match the expected columns: {header}",
                retryable=False,
            )
        with closing(sqlite3.connect(str(database_path))) as connection:
            present_tables = {
                row[0]
                for row in connection.execute(
                    "select name from sqlite_master where type = 'table'"
                )
            }
    except sqlite3.Error as error:
        raise TaskFailure(
            f"Retail operations SQLite source is unreadable: {error}",
            retryable=False,
        ) from error
    expected_tables = {"customers", "products", "returns"}
    missing_tables = sorted(expected_tables - present_tables)
    if missing_tables:
        raise TaskFailure(
            "Retail operations database is missing tables: "
            + ", ".join(missing_tables),
            retryable=False,
        )
    return {
        "sources_available": True,
        "sales_header_columns": len(header),
        "sqlite_tables": sorted(expected_tables),
    }


def run_ingestion(
    context: TaskContext, timeout_seconds: float
) -> dict[str, Any]:
    _run_command(
        context,
        [_project_python(context.config), "-m", "ingestion.pipeline"],
        timeout_seconds,
    )
    path = context.config.root / "evidence" / "03_data_ingestion" / "ingestion_summary.json"
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise TaskFailure(
            f"Could not read the ingestion run summary: {error}", retryable=False
        ) from error
    if summary.get("pipeline_status") != "completed":
        raise TaskFailure(
            "Ingestion did not complete without rejected records.",
            retryable=False,
        )
    baseline = summary.get("baseline_reconciliation", {})
    if baseline.get("status") != "verified" or baseline.get("matches") is not True:
        raise TaskFailure(
            "Ingestion did not verify the clean synthetic baseline.",
            retryable=False,
        )
    counts = summary.get("source_counts", {})
    if counts != BASELINE_COUNTS:
        raise TaskFailure(
            f"Ingestion source counts differ from the expected baseline: {counts}",
            retryable=False,
        )
    return {
        "source_run_id": summary.get("run_id"),
        "source_record_counts": counts,
        "accepted_record_counts": summary.get("accepted_counts"),
        "rejected_record_counts": summary.get("rejected_counts"),
        "financial_totals": summary.get("financial_totals"),
    }


def load_duckdb_sources(
    context: TaskContext, timeout_seconds: float
) -> dict[str, Any]:
    stdout, _ = _run_command(
        context,
        [
            _project_python(context.config),
            "scripts/load_dbt_sources.py",
            "--root",
            str(context.config.root),
        ],
        timeout_seconds,
    )
    result = _json_stdout(stdout, "DuckDB source loader")
    if result.get("record_counts") != BASELINE_COUNTS:
        raise TaskFailure(
            f"DuckDB source counts differ from baseline: {result.get('record_counts')}",
            retryable=False,
        )
    return result


def build_dbt_models(
    context: TaskContext, timeout_seconds: float
) -> dict[str, Any]:
    command = _dbt_command(context.config) + [
        "build",
        "--project-dir",
        "dbt_retail",
        "--profiles-dir",
        "dbt_retail",
    ]
    _run_command(context, command, timeout_seconds)
    results_path = context.config.root / "dbt_retail" / "target" / "run_results.json"
    try:
        run_results = json.loads(results_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise TaskFailure(
            f"Could not read dbt build results: {error}", retryable=False
        ) from error
    results = run_results.get("results", [])
    failures = [
        result
        for result in results
        if result.get("status") not in ("success", "pass", "warn")
    ]
    tests = [
        result for result in results if result.get("unique_id", "").startswith("test.")
    ]
    models = [
        result for result in results if result.get("unique_id", "").startswith("model.")
    ]
    if failures or not tests:
        raise TaskFailure(
            f"dbt build results are incomplete or contain failures "
            f"({len(failures)} unsuccessful nodes; {len(tests)} tests).",
            retryable=False,
        )
    return {
        "dbt_invocation_id": run_results.get("metadata", {}).get("invocation_id"),
        "model_count": len(models),
        "data_test_count": len(tests),
        "successful_node_count": len(results),
    }


def reconcile_warehouse(
    context: TaskContext, timeout_seconds: float
) -> dict[str, Any]:
    stdout, _ = _run_command(
        context,
        [
            _project_python(context.config),
            "scripts/verify_warehouse.py",
            "--root",
            str(context.config.root),
        ],
        timeout_seconds,
    )
    report = _json_stdout(stdout, "Warehouse reconciliation")
    if report.get("pipeline_status") != "passed" or report.get("failures"):
        raise TaskFailure(
            f"Warehouse reconciliation failed: {report.get('failures')}",
            retryable=False,
        )
    return {
        "report_path": report.get("report_path"),
        "counts": report.get("counts"),
        "financial_totals": report.get("financial_totals"),
        "checks": report.get("checks"),
    }


def export_gold_to_staging(
    context: TaskContext, timeout_seconds: float
) -> dict[str, Any]:
    stdout, _ = _run_command(
        context,
        [
            _project_python(context.config),
            "scripts/export_gold.py",
            "--root",
            str(context.config.root),
            "--output-dir",
            str(context.staging_dir),
            "--manifest-data-dir",
            str(context.config.gold_dir),
            "--pipeline-run-id",
            context.run_id,
        ],
        timeout_seconds,
    )
    result = _json_stdout(stdout, "Gold export")
    return {
        "staging_manifest": str(context.staging_dir / "manifest.json"),
        "record_counts": {
            name: details["record_count"]
            for name, details in result.get("datasets", {}).items()
        },
        "financial_totals": result.get("financial_totals"),
        "source_run_id": result.get("source_run_id"),
    }


def finalize_audit_and_publish(
    context: TaskContext, _timeout_seconds: float
) -> dict[str, Any]:
    return publish_staged_gold(
        context.config,
        run_id=context.run_id,
        staging_dir=context.staging_dir,
    )


def build_tasks(
    context: TaskContext,
    overrides: Mapping[str, TaskAction] | None = None,
) -> list[TaskSpec]:
    """Create the fixed dependency chain, allowing isolated task substitution."""
    actions: dict[str, TaskAction] = {
        "source_availability": verify_source_availability,
        "ingestion": run_ingestion,
        "duckdb_load": load_duckdb_sources,
        "dbt_build": build_dbt_models,
        "warehouse_reconciliation": reconcile_warehouse,
        "gold_export": export_gold_to_staging,
        "final_audit": finalize_audit_and_publish,
    }
    if overrides:
        unknown = set(overrides) - set(TASK_ORDER)
        if unknown:
            raise ValueError(f"Unknown task override(s): {sorted(unknown)}")
        actions.update(overrides)
    dependencies = {
        "source_availability": (),
        "ingestion": ("source_availability",),
        "duckdb_load": ("ingestion",),
        "dbt_build": ("duckdb_load",),
        "warehouse_reconciliation": ("dbt_build",),
        "gold_export": ("warehouse_reconciliation",),
        "final_audit": ("gold_export",),
    }
    return [
        TaskSpec(name, dependencies[name], actions[name]) for name in TASK_ORDER
    ]
