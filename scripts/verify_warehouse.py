"""Independently reconcile DuckDB sources, facts, dimensions, and totals."""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_COUNTS = {
    "sales": 5000,
    "customers": 250,
    "products": 100,
    "returns": 500,
}
EXPECTED_TOTALS = {
    "gross_revenue": "6756895.91",
    "refunds": "424108.86",
    "net_revenue": "6332787.05",
}


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def verify(root: Path = ROOT) -> dict[str, Any]:
    root = root.resolve()
    database = root / "data" / "warehouse" / "retailiq.duckdb"
    report_path = root / "evidence" / "05_dbt_modelling" / "warehouse_reconciliation.json"
    report: dict[str, Any] = {
        "verified_at_utc": datetime.now(UTC).isoformat(),
        "warehouse": database.relative_to(root).as_posix(),
        "pipeline_status": "failed",
        "checks": {},
        "failures": [],
    }
    summary_path = root / "evidence" / "03_data_ingestion" / "ingestion_summary.json"
    if summary_path.is_file():
        report["source_run_id"] = json.loads(
            summary_path.read_text(encoding="utf-8")
        ).get("run_id")

    try:
        if not database.is_file():
            raise FileNotFoundError(f"DuckDB warehouse does not exist: {database}")
        connection = duckdb.connect(str(database), read_only=True)
        try:
            count_tables = {
                "source_sales": "raw.sales",
                "fact_sales": "main.fact_sales",
                "source_customers": "raw.customers",
                "dim_customer": "main.dim_customer",
                "source_products": "raw.products",
                "dim_product": "main.dim_product",
                "source_returns": "raw.returns",
                "fact_returns": "main.fact_returns",
            }
            counts = {
                name: connection.execute(f"select count(*) from {relation}").fetchone()[0]
                for name, relation in count_tables.items()
            }
            count_checks = {
                "sales_source_to_fact": counts["source_sales"] == counts["fact_sales"] == EXPECTED_COUNTS["sales"],
                "customers_source_to_dimension": counts["source_customers"] == counts["dim_customer"] == EXPECTED_COUNTS["customers"],
                "products_source_to_dimension": counts["source_products"] == counts["dim_product"] == EXPECTED_COUNTS["products"],
                "returns_source_to_fact": counts["source_returns"] == counts["fact_returns"] == EXPECTED_COUNTS["returns"],
            }
            date_count = connection.execute(
                "select count(*) from main.dim_date"
            ).fetchone()[0]
            date_bounds = connection.execute(
                "select min(date_day), max(date_day), count(distinct date_day) "
                "from main.dim_date"
            ).fetchone()
            source_date_bounds = connection.execute(
                """
                select min(event_date), max(event_date)
                from (
                    select sale_date as event_date from raw.sales
                    union all
                    select return_date from raw.returns
                )
                """
            ).fetchone()
            expected_date_count = (source_date_bounds[1] - source_date_bounds[0]).days + 1
            count_checks["date_dimension_covers_source_range"] = (
                date_count == expected_date_count
                and date_bounds[0] == source_date_bounds[0]
                and date_bounds[1] == source_date_bounds[1]
                and date_bounds[2] == date_count
            )

            key_specs = {
                "raw_sales.sale_id": ("raw.sales", "sale_id"),
                "raw_customers.customer_id": ("raw.customers", "customer_id"),
                "raw_products.product_id": ("raw.products", "product_id"),
                "raw_returns.return_id": ("raw.returns", "return_id"),
                "dim_customer.customer_key": ("main.dim_customer", "customer_key"),
                "dim_product.product_key": ("main.dim_product", "product_key"),
                "dim_date.date_key": ("main.dim_date", "date_key"),
                "fact_sales.sale_id": ("main.fact_sales", "sale_id"),
                "fact_returns.return_id": ("main.fact_returns", "return_id"),
            }
            duplicate_counts = {
                name: connection.execute(
                    f"select count(*) - count(distinct {column}) from {relation}",
                ).fetchone()[0]
                for name, (relation, column) in key_specs.items()
            }
            duplicate_checks = {
                name: duplicate_count == 0
                for name, duplicate_count in duplicate_counts.items()
            }

            fk_queries = {
                "sales_customer_fk": """
                    select count(*) from main.fact_sales f
                    left join main.dim_customer d using (customer_key)
                    where d.customer_key is null
                """,
                "sales_product_fk": """
                    select count(*) from main.fact_sales f
                    left join main.dim_product d using (product_key)
                    where d.product_key is null
                """,
                "sales_date_fk": """
                    select count(*) from main.fact_sales f
                    left join main.dim_date d using (date_key)
                    where d.date_key is null
                """,
                "returns_customer_fk": """
                    select count(*) from main.fact_returns f
                    left join main.dim_customer d using (customer_key)
                    where d.customer_key is null
                """,
                "returns_product_fk": """
                    select count(*) from main.fact_returns f
                    left join main.dim_product d using (product_key)
                    where d.product_key is null
                """,
                "returns_event_date_fk": """
                    select count(*) from main.fact_returns f
                    left join main.dim_date d on f.return_date_key = d.date_key
                    where d.date_key is null
                """,
                "returns_original_date_fk": """
                    select count(*) from main.fact_returns f
                    left join main.dim_date d on f.original_sale_date_key = d.date_key
                    where d.date_key is null
                """,
                "returns_sale_fk": """
                    select count(*) from main.fact_returns r
                    left join main.fact_sales s using (sale_id)
                    where s.sale_id is null
                """,
            }
            foreign_key_violations = {
                name: connection.execute(query).fetchone()[0]
                for name, query in fk_queries.items()
            }
            foreign_key_checks = {
                name: violations == 0
                for name, violations in foreign_key_violations.items()
            }
            return_key_mismatches = connection.execute(
                """
                select count(*)
                from main.fact_returns r
                inner join main.fact_sales s using (sale_id)
                where r.customer_key != s.customer_key
                    or r.product_key != s.product_key
                    or r.original_sale_date != s.sale_date
                """
            ).fetchone()[0]

            totals_row = connection.execute(
                """
                select
                    (select sum(gross_revenue) from main.fact_sales),
                    (select sum(refund_amount) from main.fact_returns)
                """
            ).fetchone()
            financial_totals = {
                "gross_revenue": f"{totals_row[0]:.2f}",
                "refunds": f"{totals_row[1]:.2f}",
                "net_revenue": f"{totals_row[0] - totals_row[1]:.2f}",
            }
            source_totals = connection.execute(
                """
                select
                    (select sum(gross_amount) from raw.sales),
                    (select sum(refund_amount) from raw.returns)
                """
            ).fetchone()
            source_financial_totals = {
                "gross_revenue": f"{source_totals[0]:.2f}",
                "refunds": f"{source_totals[1]:.2f}",
                "net_revenue": f"{source_totals[0] - source_totals[1]:.2f}",
            }
        finally:
            connection.close()

        checks = {
            "record_counts": count_checks,
            "unique_primary_keys": duplicate_checks,
            "foreign_key_integrity": foreign_key_checks,
            "return_dimension_keys_match_sale": return_key_mismatches == 0,
            "financial_reconciliation": (
                financial_totals == EXPECTED_TOTALS
                and source_financial_totals == EXPECTED_TOTALS
                and financial_totals == source_financial_totals
            ),
        }
        report.update(
            {
                "counts": counts | {"dim_date": date_count},
                "expected_counts": EXPECTED_COUNTS,
                "duplicate_key_counts": duplicate_counts,
                "foreign_key_violation_counts": foreign_key_violations,
                "return_dimension_key_mismatches": return_key_mismatches,
                "financial_totals": financial_totals,
                "source_financial_totals": source_financial_totals,
                "expected_financial_totals": EXPECTED_TOTALS,
                "checks": checks,
            }
        )
        report["failures"] = [
            f"{group}.{name}"
            for group, group_checks in checks.items()
            for name, passed in (
                group_checks.items() if isinstance(group_checks, dict) else [(group, group_checks)]
            )
            if not passed
        ]
        report["pipeline_status"] = "passed" if not report["failures"] else "failed"
    except (
        duckdb.Error,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        json.JSONDecodeError,
    ) as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)}
        report["failures"].append(str(error))
    _write_report(report_path, report)
    report["report_path"] = report_path.relative_to(root).as_posix()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    report = verify(args.root)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["pipeline_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
