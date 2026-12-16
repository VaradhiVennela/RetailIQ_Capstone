"""Reliability and audit tests for sequential pipeline orchestration."""

import csv
import json
import sqlite3

import pytest

import orchestration.audit as orchestration_audit
from orchestration.audit import GOLD_DATASET_NAMES, GOLD_RECORD_COUNTS
from orchestration.config import TASK_ORDER, OrchestrationConfig
from orchestration.pipeline import run_pipeline
from orchestration.retry import TaskFailure
from orchestration.tasks import (
    TaskContext,
    _retryable_command_error,
    verify_source_availability,
)

BASELINE_COUNTS = {
    "sales": 5000,
    "customers": 250,
    "products": 100,
    "returns": 500,
}
BASELINE_TOTALS = {
    "gross_revenue": "6756895.91",
    "refunds": "424108.86",
    "net_revenue": "6332787.05",
}


def successful_task_overrides(calls=None):
    calls = calls if calls is not None else []

    def action(name, result=None):
        def run(_context, timeout):
            assert timeout > 0
            calls.append(name)
            return result or {"task": name}

        return run

    return {
        "source_availability": action(
            "source_availability", {"sources_available": True}
        ),
        "ingestion": action(
            "ingestion",
            {
                "source_run_id": "synthetic-run",
                "source_record_counts": dict(BASELINE_COUNTS),
                "accepted_record_counts": dict(BASELINE_COUNTS),
                "rejected_record_counts": {name: 0 for name in BASELINE_COUNTS},
                "financial_totals": dict(BASELINE_TOTALS),
            },
        ),
        "duckdb_load": action(
            "duckdb_load", {"record_counts": dict(BASELINE_COUNTS)}
        ),
        "dbt_build": action(
            "dbt_build", {"model_count": 15, "data_test_count": 100}
        ),
        "warehouse_reconciliation": action(
            "warehouse_reconciliation",
            {
                "checks": {
                    "record_counts": {"sales": True, "returns": True},
                    "financial_reconciliation": True,
                },
                "financial_totals": dict(BASELINE_TOTALS),
            },
        ),
        "gold_export": action(
            "gold_export",
            {
                "record_counts": dict(GOLD_RECORD_COUNTS),
                "financial_totals": dict(BASELINE_TOTALS),
            },
        ),
        "final_audit": action(
            "final_audit",
            {
                "record_counts": dict(GOLD_RECORD_COUNTS),
                "manifest_published": True,
                "manifest_path": "data/gold/manifest.json",
            },
        ),
    }


def test_successful_orchestration_runs_in_dependency_order_and_audits(tmp_path):
    calls = []
    config = OrchestrationConfig(root=tmp_path, backoff_base_seconds=0)

    report = run_pipeline(config, task_overrides=successful_task_overrides(calls))

    assert calls == list(TASK_ORDER)
    assert report["overall_pipeline_status"] == "completed"
    assert report["failed_task"] is None
    assert report["source_record_counts"] == BASELINE_COUNTS
    assert report["output_record_counts"] == GOLD_RECORD_COUNTS
    assert report["financial_reconciliation"]["status"] == "passed"
    assert len(report["task_results"]) == len(TASK_ORDER)
    for task in report["task_results"]:
        assert task["task_status"] == "succeeded"
        assert task["attempt_count"] == 1
        assert task["started_at_utc"]
        assert task["ended_at_utc"]
        assert task["duration_seconds"] >= 0

    audit_path = tmp_path / report["audit_report_path"]
    saved_report = json.loads(audit_path.read_text(encoding="utf-8"))
    assert saved_report["pipeline_run_id"] == report["pipeline_run_id"]
    assert saved_report["overall_pipeline_status"] == "completed"
    assert saved_report["source_record_counts"] == BASELINE_COUNTS
    assert saved_report["output_record_counts"] == GOLD_RECORD_COUNTS


def test_dependency_order_is_enforced(tmp_path):
    completed = set()
    overrides = {}
    for name in TASK_ORDER:
        dependencies = {
            "source_availability": (),
            "ingestion": ("source_availability",),
            "duckdb_load": ("ingestion",),
            "dbt_build": ("duckdb_load",),
            "warehouse_reconciliation": ("dbt_build",),
            "gold_export": ("warehouse_reconciliation",),
            "final_audit": ("gold_export",),
        }[name]

        def action(_context, _timeout, *, task_name=name, requires=dependencies):
            assert set(requires).issubset(completed)
            completed.add(task_name)
            return successful_task_overrides()[task_name](None, 1)

        overrides[name] = action

    report = run_pipeline(
        OrchestrationConfig(root=tmp_path), task_overrides=overrides
    )

    assert report["overall_pipeline_status"] == "completed"
    assert completed == set(TASK_ORDER)


def test_transient_task_failure_retries_with_exponential_backoff(tmp_path):
    calls = []
    delays = []
    overrides = successful_task_overrides(calls)

    def flaky_load(_context, _timeout):
        calls.append("duckdb_load")
        if calls.count("duckdb_load") < 3:
            raise TaskFailure("temporary DuckDB lock", retryable=True)
        return {"record_counts": dict(BASELINE_COUNTS)}

    overrides["duckdb_load"] = flaky_load
    report = run_pipeline(
        OrchestrationConfig(root=tmp_path, backoff_base_seconds=0.25),
        task_overrides=overrides,
        sleeper=delays.append,
    )

    assert report["overall_pipeline_status"] == "completed"
    load_record = next(
        task for task in report["task_results"] if task["task_name"] == "duckdb_load"
    )
    assert load_record["attempt_count"] == 3
    assert len(load_record["error_messages"]) == 2
    assert delays == [0.25, 0.5]


def test_non_retryable_failure_alerts_and_skips_downstream_tasks(tmp_path):
    calls = []
    overrides = successful_task_overrides(calls)

    def invalid_ingestion(_context, _timeout):
        calls.append("ingestion")
        raise TaskFailure("deterministic schema validation failure", retryable=False)

    overrides["ingestion"] = invalid_ingestion
    report = run_pipeline(
        OrchestrationConfig(root=tmp_path), task_overrides=overrides
    )

    assert report["overall_pipeline_status"] == "failed"
    assert report["failed_task"] == "ingestion"
    assert calls == ["source_availability", "ingestion"]
    task_states = {task["task_name"]: task for task in report["task_results"]}
    assert task_states["ingestion"]["attempt_count"] == 1
    for name in TASK_ORDER[2:]:
        assert task_states[name]["task_status"] == "skipped"
        assert task_states[name]["blocked_by"] == "ingestion"

    alert_path = tmp_path / report["failure_alert_path"]
    alert = json.loads(alert_path.read_text(encoding="utf-8"))
    assert alert["pipeline_run_id"] == report["pipeline_run_id"]
    assert alert["failed_task"] == "ingestion"
    assert alert["error_message"] == "deterministic schema validation failure"
    assert alert["delivery"] == "local_only"
    assert alert["external_email_sent"] is False
    assert alert["recommended_corrective_action"]


def test_retry_exhaustion_stops_after_three_attempts(tmp_path):
    attempts = []
    delays = []
    overrides = successful_task_overrides()

    def always_transient(_context, _timeout):
        attempts.append(1)
        raise TaskFailure("temporary adapter connection failure", retryable=True)

    overrides["dbt_build"] = always_transient
    report = run_pipeline(
        OrchestrationConfig(root=tmp_path, backoff_base_seconds=0.1),
        task_overrides=overrides,
        sleeper=delays.append,
    )

    assert report["overall_pipeline_status"] == "failed"
    assert report["failed_task"] == "dbt_build"
    assert len(attempts) == 3
    assert delays == [0.1, 0.2]
    states = {task["task_name"]: task for task in report["task_results"]}
    assert states["dbt_build"]["attempt_count"] == 3
    assert states["warehouse_reconciliation"]["task_status"] == "skipped"
    assert states["gold_export"]["task_status"] == "skipped"
    assert states["final_audit"]["task_status"] == "skipped"


def test_source_availability_checks_synthetic_sources_in_temporary_root(tmp_path):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    with (raw_dir / "sales.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            (
                "sale_id",
                "customer_id",
                "product_id",
                "sale_date",
                "quantity",
                "unit_price",
                "gross_amount",
                "payment_method",
            )
        )
        writer.writerow(
            ("S000001", "C0001", "P0001", "2025-01-01", 1, "1.00", "1.00", "Card")
        )
    with sqlite3.connect(raw_dir / "retail_operations.db") as connection:
        for table in ("customers", "products", "returns"):
            connection.execute(f'create table "{table}" (record_id text)')
    context = TaskContext(
        config=OrchestrationConfig(root=tmp_path),
        run_id="synthetic-test-run",
        staging_dir=tmp_path / "data" / "gold" / ".orchestration-staging-test",
    )

    result = verify_source_availability(context, 1)

    assert result["sources_available"] is True
    assert result["sales_header_columns"] == 8
    assert result["sqlite_tables"] == ["customers", "products", "returns"]


def test_max_attempts_cannot_exceed_three():
    with pytest.raises(ValueError, match="between 1 and 3"):
        OrchestrationConfig(max_attempts=4)


def test_command_retry_classification_excludes_deterministic_test_failures():
    assert not _retryable_command_error(
        "dbt test failure: failure in test assert_baseline_record_counts"
    )
    assert not _retryable_command_error(
        "schema validation failed: no such column"
    )
    assert _retryable_command_error("database is locked; retry later")


def test_existing_lock_prevents_overlapping_execution(tmp_path):
    config = OrchestrationConfig(root=tmp_path)
    config.lock_path.parent.mkdir(parents=True)
    config.lock_path.write_text('{"pid": 123}', encoding="utf-8")
    calls = []

    report = run_pipeline(
        config, task_overrides=successful_task_overrides(calls)
    )

    assert report["overall_pipeline_status"] == "failed"
    assert report["failed_task"] == "pipeline_lock"
    assert calls == []
    alert = json.loads((tmp_path / report["failure_alert_path"]).read_text())
    assert alert["failed_task"] == "pipeline_lock"
    assert alert["delivery"] == "local_only"
    assert config.lock_path.is_file()
    config.lock_path.unlink()


def test_partial_gold_publication_removes_readiness_manifest(tmp_path, monkeypatch):
    config = OrchestrationConfig(root=tmp_path)
    staging_dir = config.gold_dir / ".orchestration-staging-test"
    staging_dir.mkdir(parents=True)
    config.gold_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = config.gold_dir / "manifest.json"
    manifest_path.write_text('{"ready": true}', encoding="utf-8")
    for name in GOLD_DATASET_NAMES:
        (staging_dir / f"{name}.parquet").write_text("staged", encoding="utf-8")
    (staging_dir / "manifest.json").write_text("new manifest", encoding="utf-8")

    monkeypatch.setattr(
        orchestration_audit,
        "_validate_staged_gold",
        lambda *_args: {"record_counts": {}, "financial_totals": {}},
    )
    replace = orchestration_audit.os.replace
    replace_calls = 0

    def fail_second_replace(source, destination):
        nonlocal replace_calls
        replace_calls += 1
        if replace_calls == 2:
            raise OSError("simulated disk failure during publication")
        replace(source, destination)

    monkeypatch.setattr(orchestration_audit.os, "replace", fail_second_replace)

    with pytest.raises(OSError, match="simulated disk failure"):
        orchestration_audit.publish_staged_gold(
            config,
            run_id="synthetic-test-run",
            staging_dir=staging_dir,
        )

    assert not manifest_path.exists()
    assert (config.gold_dir / "dim_customer.parquet").read_text(
        encoding="utf-8"
    ) == "staged"
