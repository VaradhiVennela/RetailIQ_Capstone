"""Export successfully dbt-tested dimensions, facts, and marts as Gold Parquet."""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATASETS = (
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


def _validate_dbt_build(root: Path) -> dict[str, Any]:
    result_path = root / "dbt_retail" / "target" / "run_results.json"
    if not result_path.is_file():
        raise FileNotFoundError(
            "dbt run_results.json is missing; run dbt build successfully before export."
        )
    result = json.loads(result_path.read_text(encoding="utf-8"))
    results = result.get("results", [])
    statuses = [item.get("status") for item in results]
    test_results = [
        item for item in results if item.get("unique_id", "").startswith("test.")
    ]
    if not test_results or not any(
        item.get("status") in ("success", "pass", "warn") for item in test_results
    ):
        raise ValueError("dbt run results contain no successful test results.")
    failures = [status for status in statuses if status not in ("success", "pass", "warn")]
    if failures:
        raise ValueError(f"dbt run results include unsuccessful nodes: {failures}")
    return result


def export_gold(
    root: Path = ROOT,
    output_dir: Path | None = None,
    manifest_data_dir: Path | None = None,
    pipeline_run_id: str | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    database = root / "data" / "warehouse" / "retailiq.duckdb"
    output_dir = (output_dir or root / "data" / "gold").resolve()
    manifest_data_dir = (manifest_data_dir or output_dir).resolve()
    if not database.is_file():
        raise FileNotFoundError(f"DuckDB warehouse does not exist: {database}")
    run_result = _validate_dbt_build(root)
    output_dir.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(database), read_only=True)
    datasets: dict[str, Any] = {}
    try:
        for name in DATASETS:
            exists = connection.execute(
                """
                select count(*)
                from information_schema.tables
                where table_schema = 'main' and table_name = ?
                """,
                [name],
            ).fetchone()[0]
            if not exists:
                raise ValueError(f"Tested dbt relation main.{name} is missing.")
            output_path = output_dir / f"{name}.parquet"
            temporary_path = output_dir / f".{name}.{uuid4().hex}.tmp.parquet"
            try:
                target_literal = temporary_path.resolve().as_posix().replace("'", "''")
                connection.execute(
                    f'copy (select * from main."{name}") to \'{target_literal}\' '
                    "(format parquet, compression zstd)"
                )
                os.replace(temporary_path, output_path)
            finally:
                if temporary_path.exists():
                    temporary_path.unlink()
            manifest_dataset_path = (
                manifest_data_dir / f"{name}.parquet"
            ).relative_to(root)
            columns = connection.execute(
                """
                select column_name, data_type, is_nullable
                from information_schema.columns
                where table_schema = 'main' and table_name = ?
                order by ordinal_position
                """,
                [name],
            ).fetchall()
            row_count = connection.execute(
                f'select count(*) from main."{name}"'
            ).fetchone()[0]
            datasets[name] = {
                "path": manifest_dataset_path.as_posix(),
                "record_count": row_count,
                "schema": [
                    {"name": column, "type": data_type, "nullable": nullable == "YES"}
                    for column, data_type, nullable in columns
                ],
            }
        totals = connection.execute(
            """
            select gross_revenue_transaction_date,
                total_refunds_return_date, net_revenue_lifetime
            from main.mart_revenue_summary
            """
        ).fetchone()
        financial_totals = {
            "gross_revenue": f"{totals[0]:.2f}",
            "refunds": f"{totals[1]:.2f}",
            "net_revenue": f"{totals[2]:.2f}",
        }
    finally:
        connection.close()

    ingestion_summary = root / "evidence" / "03_data_ingestion" / "ingestion_summary.json"
    source_run_id = None
    if ingestion_summary.is_file():
        source_run_id = json.loads(
            ingestion_summary.read_text(encoding="utf-8")
        ).get("run_id")
    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source_run_id": source_run_id,
        "pipeline_run_id": pipeline_run_id,
        "dbt_invocation_id": run_result.get("metadata", {}).get("invocation_id"),
        "financial_totals": financial_totals,
        "datasets": datasets,
    }
    manifest_path = output_dir / "manifest.json"
    temporary_manifest = output_dir / f".manifest.{uuid4().hex}.tmp"
    try:
        temporary_manifest.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_manifest, manifest_path)
    finally:
        if temporary_manifest.exists():
            temporary_manifest.unlink()
    manifest["manifest_path"] = manifest_path.relative_to(root).as_posix()
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--manifest-data-dir", type=Path)
    parser.add_argument("--pipeline-run-id")
    args = parser.parse_args()
    result = export_gold(
        args.root,
        output_dir=args.output_dir,
        manifest_data_dir=args.manifest_data_dir,
        pipeline_run_id=args.pipeline_run_id,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
