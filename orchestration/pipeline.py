"""Sequential orchestration for the existing RetailIQ project components."""

import argparse
import json
import sys
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from orchestration.alerts import write_failure_alert
from orchestration.audit import (
    acquire_run_lock,
    cleanup_staging,
    write_run_report,
)
from orchestration.config import DEFAULT_TIMEOUTS, ROOT, OrchestrationConfig
from orchestration.retry import RetryExhausted, TaskFailure, run_with_retry
from orchestration.tasks import TaskAction, TaskContext, build_tasks


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _task_record(
    *,
    name: str,
    status: str,
    started_at: str | None,
    ended_at: str | None,
    duration_seconds: float,
    attempt_count: int,
    errors: list[dict[str, str]] | None = None,
    result: dict[str, Any] | None = None,
    blocked_by: str | None = None,
) -> dict[str, Any]:
    return {
        "task_name": name,
        "started_at_utc": started_at,
        "ended_at_utc": ended_at,
        "duration_seconds": round(duration_seconds, 6),
        "attempt_count": attempt_count,
        "task_status": status,
        "error_messages": errors or [],
        "result": result or {},
        "blocked_by": blocked_by,
    }


def _report_payload(
    *,
    run_id: str,
    started_at: str,
    task_records: list[dict[str, Any]],
    task_results: dict[str, dict[str, Any]],
    failed_task: str | None,
    error_message: str | None,
) -> dict[str, Any]:
    ingestion = task_results.get("ingestion", {})
    reconciliation = task_results.get("warehouse_reconciliation", {})
    exported = task_results.get("gold_export", {})
    finalized = task_results.get("final_audit", {})
    checks = reconciliation.get("checks")
    financial_totals = reconciliation.get("financial_totals")

    finished_at = _utc_now()
    started = datetime.fromisoformat(started_at)
    finished = datetime.fromisoformat(finished_at)
    duration = max(0.0, (finished - started).total_seconds())
    output_counts = finalized.get("record_counts") or exported.get("record_counts", {})
    report = {
        "pipeline_run_id": run_id,
        "started_at_utc": started_at,
        "ended_at_utc": finished_at,
        "execution_duration_seconds": round(duration, 6),
        "overall_pipeline_status": "failed" if failed_task else "completed",
        "failed_task": failed_task,
        "error_message": error_message,
        "task_results": task_records,
        "source_record_counts": ingestion.get("source_record_counts", {}),
        "accepted_record_counts": ingestion.get("accepted_record_counts", {}),
        "rejected_record_counts": ingestion.get("rejected_record_counts", {}),
        "output_record_counts": output_counts,
        "source_run_id": ingestion.get("source_run_id"),
        "financial_reconciliation": {
            "status": "passed" if checks and all(
                passed
                for value in checks.values()
                for passed in (
                    value.values() if isinstance(value, dict) else (value,)
                )
            ) else "not_verified",
            "checks": checks or {},
            "financial_totals": financial_totals or {},
        },
        "gold_manifest_published": bool(finalized.get("manifest_published")),
        "gold_manifest_path": finalized.get("manifest_path"),
    }
    if error_message:
        report["error_message"] = error_message
    return report


def _write_failure_alert_for_report(
    config: OrchestrationConfig, report: dict[str, Any]
) -> str | None:
    if report["overall_pipeline_status"] != "failed":
        return None
    alert_path = write_failure_alert(
        config,
        run_id=report["pipeline_run_id"],
        failed_task=report["failed_task"] or "final_audit",
        error_message=report["error_message"] or "Pipeline failed.",
    )
    return alert_path.relative_to(config.root).as_posix()


def run_pipeline(
    config: OrchestrationConfig | None = None,
    *,
    task_overrides: Mapping[str, TaskAction] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run tasks sequentially, stop on failure, and persist audit/alert records."""
    config = config or OrchestrationConfig()
    run_id = str(uuid4())
    started_at = _utc_now()
    staging_dir = config.gold_dir / f".orchestration-staging-{run_id}"
    context = TaskContext(config=config, run_id=run_id, staging_dir=staging_dir)
    task_records: list[dict[str, Any]] = []
    task_results: dict[str, dict[str, Any]] = {}
    failed_task: str | None = None
    error_message: str | None = None
    lock_context = acquire_run_lock(config, run_id)
    lock_acquired = False

    try:
        lock_context.__enter__()
        lock_acquired = True
    except TaskFailure as error:
        failed_task = "pipeline_lock"
        error_message = str(error)
        now = _utc_now()
        task_records.append(
            _task_record(
                name="pipeline_lock",
                status="failed",
                started_at=now,
                ended_at=now,
                duration_seconds=0,
                attempt_count=1,
                errors=[{"type": type(error).__name__, "message": str(error)}],
            )
        )

    try:
        if lock_acquired:
            tasks = build_tasks(context, task_overrides)
            for task in tasks:
                blocked_dependencies = [
                    dependency
                    for dependency in task.dependencies
                    if not any(
                        record["task_name"] == dependency
                        and record["task_status"] == "succeeded"
                        for record in task_records
                    )
                ]
                if failed_task or blocked_dependencies:
                    blocker = failed_task or blocked_dependencies[0]
                    task_records.append(
                        _task_record(
                            name=task.name,
                            status="skipped",
                            started_at=None,
                            ended_at=None,
                            duration_seconds=0,
                            attempt_count=0,
                            errors=[
                                {
                                    "type": "DependencyNotSatisfied",
                                    "message": f"Skipped because required task {blocker!r} did not succeed.",
                                }
                            ],
                            blocked_by=blocker,
                        )
                    )
                    continue

                task_started_at = _utc_now()
                timer = time.perf_counter()
                try:
                    def invoke(
                        timeout_seconds: float,
                        action: TaskAction = task.action,
                        task_name: str = task.name,
                    ) -> dict[str, Any]:
                        result = action(context, timeout_seconds)
                        if not isinstance(result, dict):
                            raise TaskFailure(
                                f"Task {task_name!r} returned a non-object result.",
                                retryable=False,
                            )
                        return result

                    retry_result = run_with_retry(
                        invoke,
                        max_attempts=config.max_attempts,
                        backoff_base_seconds=config.backoff_base_seconds,
                        timeout_seconds=config.timeout_for(task.name),
                        sleeper=sleeper,
                    )
                    result = retry_result.value or {}
                    task_results[task.name] = result
                    task_records.append(
                        _task_record(
                            name=task.name,
                            status="succeeded",
                            started_at=task_started_at,
                            ended_at=_utc_now(),
                            duration_seconds=time.perf_counter() - timer,
                            attempt_count=retry_result.attempt_count,
                            errors=retry_result.errors,
                            result=result,
                        )
                    )
                except RetryExhausted as error:
                    failed_task = task.name
                    error_message = str(error)
                    task_records.append(
                        _task_record(
                            name=task.name,
                            status="failed",
                            started_at=task_started_at,
                            ended_at=_utc_now(),
                            duration_seconds=time.perf_counter() - timer,
                            attempt_count=error.attempt_count,
                            errors=error.errors,
                        )
                    )
            if not failed_task and any(
                record["task_status"] != "succeeded" for record in task_records
            ):
                failed_task = "pipeline"
                error_message = "One or more required tasks did not complete."

        report = _report_payload(
            run_id=run_id,
            started_at=started_at,
            task_records=task_records,
            task_results=task_results,
            failed_task=failed_task,
            error_message=error_message,
        )
        try:
            report_path = write_run_report(config, report)
        except OSError as error:
            manifest = config.gold_dir / "manifest.json"
            final_task = task_results.get("final_audit", {})
            if final_task.get("manifest_published") and manifest.exists():
                manifest.unlink()
            raise TaskFailure(
                f"Could not persist orchestration audit report: {error}",
                retryable=False,
            ) from error
        report["audit_report_path"] = report_path.relative_to(config.root).as_posix()
        alert_path = _write_failure_alert_for_report(config, report)
        if alert_path:
            report["failure_alert_path"] = alert_path
        return report
    finally:
        if lock_acquired:
            lock_context.__exit__(None, None, None)
        cleanup_staging(config, staging_dir)


def main(config: OrchestrationConfig | None = None) -> int:
    """Run orchestration and print a concise result; failures exit non-zero."""
    if config is None:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--root", type=Path, default=ROOT)
        parser.add_argument("--max-attempts", type=int, default=3)
        parser.add_argument("--backoff-base-seconds", type=float, default=1.0)
        parser.add_argument(
            "--timeout",
            action="append",
            default=[],
            metavar="TASK=SECONDS",
            help="Override a task timeout; may be supplied more than once.",
        )
        args = parser.parse_args()
        timeouts = dict(DEFAULT_TIMEOUTS)
        for override in args.timeout:
            task_name, separator, value = override.partition("=")
            if not separator:
                parser.error(f"Invalid --timeout value {override!r}; expected TASK=SECONDS.")
            try:
                timeouts[task_name] = float(value)
            except ValueError:
                parser.error(f"Invalid timeout seconds in {override!r}.")
        try:
            config = OrchestrationConfig(
                root=args.root,
                max_attempts=args.max_attempts,
                backoff_base_seconds=args.backoff_base_seconds,
                task_timeouts=timeouts,
            )
        except ValueError as error:
            parser.error(str(error))
    try:
        report = run_pipeline(config)
    except (OSError, TaskFailure, ValueError) as error:
        print(f"RetailIQ orchestration could not complete: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "pipeline_run_id": report["pipeline_run_id"],
                "overall_pipeline_status": report["overall_pipeline_status"],
                "failed_task": report["failed_task"],
                "source_record_counts": report["source_record_counts"],
                "output_record_counts": report["output_record_counts"],
                "financial_reconciliation": report["financial_reconciliation"],
                "audit_report_path": report.get("audit_report_path"),
                "failure_alert_path": report.get("failure_alert_path"),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if report["overall_pipeline_status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
