"""Command-line entry point for the RetailIQ ingestion pipeline."""

import json
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from ingestion.audit import write_audit, write_quarantine
from ingestion.config import (
    BASELINE_COUNTS,
    BASELINE_TOTALS,
    REPORT_TABLE_ORDER,
    TABLE_ORDER,
    PipelineConfig,
)
from ingestion.extract import extract_sources
from ingestion.load import load_parquet
from ingestion.validate import ValidationResult, validate_sources


class PipelineExecutionError(RuntimeError):
    """An ingestion run failed; its audit report is available on `report`."""

    def __init__(self, message: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report


def _money_total(records: list[dict[str, Any]], field: str) -> Decimal:
    return sum((Decimal(str(record[field])) for record in records), Decimal("0.00"))


def _financial_totals(
    accepted: dict[str, list[dict[str, Any]]],
) -> dict[str, str]:
    gross = _money_total(accepted["sales"], "gross_amount")
    refunds = _money_total(accepted["returns"], "refund_amount")
    return {
        "gross_revenue": f"{gross:.2f}",
        "refunds": f"{refunds:.2f}",
        "net_revenue": f"{gross - refunds:.2f}",
    }


def _reconciliation(
    source_counts: dict[str, int | None],
    accepted_counts: dict[str, int],
    rejected_counts: dict[str, int],
) -> dict[str, dict[str, Any]]:
    result = {}
    for table in REPORT_TABLE_ORDER:
        source_count = source_counts[table]
        reconciles = (
            source_count == accepted_counts[table] + rejected_counts[table]
            if source_count is not None
            else None
        )
        result[table] = {
            "source_count": source_count,
            "accepted_count": accepted_counts[table],
            "rejected_count": rejected_counts[table],
            "reconciles": reconciles,
        }
    return result


def _baseline_reconciliation(
    config: PipelineConfig,
    source_counts: dict[str, int | None],
    totals: dict[str, str],
    rejected_total: int,
) -> dict[str, Any]:
    if not config.enforce_baseline:
        return {"status": "disabled"}
    if rejected_total:
        return {
            "status": "not_verified_due_to_rejections",
            "expected_counts": BASELINE_COUNTS,
            "actual_counts": source_counts,
            "expected_totals": BASELINE_TOTALS,
            "actual_totals": totals,
        }
    matches = (
        source_counts == BASELINE_COUNTS
        and totals == BASELINE_TOTALS
    )
    return {
        "status": "verified" if matches else "mismatch",
        "matches": matches,
        "expected_counts": BASELINE_COUNTS,
        "actual_counts": source_counts,
        "expected_totals": BASELINE_TOTALS,
        "actual_totals": totals,
    }


def _make_report(
    *,
    run_id: str,
    started_at: str,
    execution_seconds: float,
    source_counts: dict[str, int | None],
    accepted_counts: dict[str, int],
    rejected_counts: dict[str, int],
    failure_counts: dict[str, int],
    status: str,
    totals: dict[str, str],
    baseline: dict[str, Any],
    quarantine_path: str | None,
    error: Exception | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "run_id": run_id,
        "started_at_utc": started_at,
        "execution_time_seconds": round(execution_seconds, 6),
        "source_counts": source_counts,
        "accepted_counts": accepted_counts,
        "rejected_counts": rejected_counts,
        "validation_failures": failure_counts,
        "pipeline_status": status,
        "record_count_reconciliation": _reconciliation(
            source_counts, accepted_counts, rejected_counts
        ),
        "financial_totals": totals,
        "baseline_reconciliation": baseline,
        "quarantine_file": quarantine_path,
    }
    if error is not None:
        report["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
    return report


def run(config: PipelineConfig | None = None) -> dict[str, Any]:
    """Execute extraction, validation, quarantine, loading, and audit."""
    config = config or PipelineConfig()
    run_id = str(uuid4())
    started = datetime.now(UTC)
    started_at = started.isoformat()
    timer = time.perf_counter()
    source_counts: dict[str, int | None] = {table: None for table in TABLE_ORDER}
    accepted_counts = {table: 0 for table in TABLE_ORDER}
    rejected_counts = {table: 0 for table in TABLE_ORDER}
    failure_counts: dict[str, int] = {}
    accepted = {table: [] for table in TABLE_ORDER}
    quarantined: list[dict[str, Any]] = []
    totals = {"gross_revenue": "0.00", "refunds": "0.00", "net_revenue": "0.00"}
    baseline: dict[str, Any] = {"status": "not_checked"}
    validation: ValidationResult | None = None
    quarantine_path: str | None = None

    try:
        sources = extract_sources(config)
        validation = validate_sources(sources, run_id, started_at)
        source_counts = validation.source_counts
        accepted_counts = validation.accepted_counts
        rejected_counts = validation.rejected_counts
        failure_counts = validation.failure_counts
        accepted = validation.accepted
        quarantined = validation.quarantined
        totals = _financial_totals(accepted)

        schema_reconciliation = _reconciliation(
            source_counts, accepted_counts, rejected_counts
        )
        if not all(item["reconciles"] for item in schema_reconciliation.values()):
            raise ValueError("Source, accepted, and rejected record counts do not reconcile.")
        if validation.schema_errors:
            raise ValueError("; ".join(validation.schema_errors))

        rejected_total = sum(rejected_counts.values())
        baseline = _baseline_reconciliation(
            config, source_counts, totals, rejected_total
        )
        if baseline.get("status") == "mismatch":
            raise ValueError("Clean source totals do not match the synthetic baseline.")

        load_parquet(accepted, config.processed_dir)
        status = "completed_with_rejections" if rejected_total else "completed"
        quarantine_path = str(
            write_quarantine(config, started_at, run_id, quarantined).relative_to(
                config.root
            )
        )
        report = _make_report(
            run_id=run_id,
            started_at=started_at,
            execution_seconds=time.perf_counter() - timer,
            source_counts=source_counts,
            accepted_counts=accepted_counts,
            rejected_counts=rejected_counts,
            failure_counts=failure_counts,
            status=status,
            totals=totals,
            baseline=baseline,
            quarantine_path=quarantine_path,
        )
        write_audit(config, report)
        return report
    except Exception as exc:
        if quarantine_path is None:
            quarantine_path = str(
                write_quarantine(config, started_at, run_id, quarantined).relative_to(
                    config.root
                )
            )
        report = _make_report(
            run_id=run_id,
            started_at=started_at,
            execution_seconds=time.perf_counter() - timer,
            source_counts=source_counts,
            accepted_counts=accepted_counts,
            rejected_counts=rejected_counts,
            failure_counts=failure_counts,
            status="failed",
            totals=totals,
            baseline=baseline,
            quarantine_path=quarantine_path,
            error=exc,
        )
        write_audit(config, report)
        raise PipelineExecutionError(str(exc), report) from exc


def main(config: PipelineConfig | None = None) -> int:
    """CLI entry point; return a failing exit status for failed runs."""
    try:
        report = run(config)
    except PipelineExecutionError as exc:
        run_id = exc.report.get("run_id") if exc.report else "unknown"
        print(f"Ingestion failed (run {run_id}): {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "pipeline_status": report["pipeline_status"],
                "source_counts": report["source_counts"],
                "accepted_counts": report["accepted_counts"],
                "rejected_counts": report["rejected_counts"],
                "financial_totals": report["financial_totals"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
