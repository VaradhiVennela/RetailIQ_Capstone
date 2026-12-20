"""Read-only validation of packaged Gold data and the DuckDB warehouse."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from pyarrow import parquet

from ai_assistant.nlqa.query_executor import execute_template

REQUIRED_GOLD_DATASETS = {
    "dim_customer",
    "dim_date",
    "dim_product",
    "fact_returns",
    "fact_sales",
    "mart_monthly_sales",
    "mart_product_performance",
    "mart_regional_sales",
    "mart_revenue_summary",
}
EXPECTED_FINANCIAL_TOTALS = {
    "gross_revenue": Decimal("6756895.91"),
    "total_refunds": Decimal("424108.86"),
    "net_revenue": Decimal("6332787.05"),
}
QUERY_FIELDS = {
    "gross_revenue_total": "gross_revenue",
    "refunds_total": "total_refunds",
    "net_revenue_lifetime": "net_revenue",
}


def verify_analytical_data(project_root: Path) -> dict[str, Any]:
    root = project_root.resolve()
    manifest_path = root / "data" / "gold" / "manifest.json"
    warehouse_path = root / "data" / "warehouse" / "retailiq.duckdb"
    if not warehouse_path.is_file():
        raise FileNotFoundError(f"Validated DuckDB warehouse is missing: {warehouse_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(f"Gold manifest is missing: {manifest_path}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Gold manifest is invalid JSON: {manifest_path}") from error

    datasets = manifest.get("datasets")
    if not isinstance(datasets, dict) or set(datasets) != REQUIRED_GOLD_DATASETS:
        raise ValueError(
            "Gold manifest does not contain the complete expected nine-dataset set."
        )
    if not isinstance(manifest.get("pipeline_run_id"), str):
        raise TypeError("Gold manifest is missing its source pipeline run ID.")

    dataset_counts: dict[str, int] = {}
    for name in sorted(REQUIRED_GOLD_DATASETS):
        dataset = datasets[name]
        if not isinstance(dataset, dict):
            raise TypeError(f"Gold manifest entry {name!r} is not an object.")
        relative_path = dataset.get("path")
        if not isinstance(relative_path, str):
            raise TypeError(f"Gold manifest entry {name!r} has no relative path.")
        source_path = (root / relative_path).resolve()
        try:
            source_path.relative_to(root)
        except ValueError as error:
            raise ValueError(
                f"Gold dataset {name!r} resolves outside the project root."
            ) from error
        if not source_path.is_file():
            raise FileNotFoundError(f"Gold Parquet dataset is missing: {source_path}")
        metadata = parquet.ParquetFile(source_path).metadata
        actual_count = metadata.num_rows
        if actual_count != dataset.get("record_count"):
            raise ValueError(
                f"Gold dataset {name!r} has {actual_count} rows; "
                f"manifest declares {dataset.get('record_count')}."
            )
        dataset_counts[name] = actual_count

    financial_totals: dict[str, str] = {}
    for query_id, field in QUERY_FIELDS.items():
        execution = execute_template(
            query_id,
            {},
            database_path=warehouse_path,
        )
        if len(execution.rows) != 1 or field not in execution.rows[0]:
            raise ValueError(
                f"Approved financial query {query_id!r} returned an invalid shape."
            )
        actual = Decimal(str(execution.rows[0][field]))
        expected = EXPECTED_FINANCIAL_TOTALS[field]
        if actual != expected:
            raise ValueError(
                f"{field} is {actual}, expected the validated baseline {expected}."
            )
        financial_totals[field] = format(actual, "f")

    return {
        "gold_dataset_count": len(dataset_counts),
        "gold_record_counts": dataset_counts,
        "pipeline_run_id": manifest["pipeline_run_id"],
        "financial_totals": financial_totals,
    }
