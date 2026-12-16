"""Load validated Activity 03 Parquet files into DuckDB's raw schema."""

import argparse
import json
from pathlib import Path

import duckdb

TABLE_SCHEMAS = {
    "sales": (
        ("sale_id", "VARCHAR"),
        ("customer_id", "VARCHAR"),
        ("product_id", "VARCHAR"),
        ("sale_date", "DATE"),
        ("quantity", "BIGINT"),
        ("unit_price", "DECIMAL(18, 2)"),
        ("gross_amount", "DECIMAL(18, 2)"),
        ("payment_method", "VARCHAR"),
    ),
    "customers": (
        ("customer_id", "VARCHAR"),
        ("customer_segment", "VARCHAR"),
        ("city", "VARCHAR"),
        ("region", "VARCHAR"),
        ("join_date", "DATE"),
    ),
    "products": (
        ("product_id", "VARCHAR"),
        ("product_name", "VARCHAR"),
        ("category", "VARCHAR"),
        ("unit_price", "DECIMAL(18, 2)"),
        ("unit_cost", "DECIMAL(18, 2)"),
    ),
    "returns": (
        ("return_id", "VARCHAR"),
        ("sale_id", "VARCHAR"),
        ("return_date", "DATE"),
        ("return_quantity", "BIGINT"),
        ("refund_amount", "DECIMAL(18, 2)"),
        ("return_reason", "VARCHAR"),
    ),
}

ROOT = Path(__file__).resolve().parents[1]


def load_sources(root: Path = ROOT) -> dict[str, object]:
    """Replace raw tables in one transaction using explicit source types."""
    root = root.resolve()
    processed = root / "data" / "processed"
    warehouse = root / "data" / "warehouse" / "retailiq.duckdb"
    missing = [
        str(processed / f"{table}.parquet")
        for table in TABLE_SCHEMAS
        if not (processed / f"{table}.parquet").is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "Validated Parquet source file(s) are missing: " + ", ".join(missing)
        )

    warehouse.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(warehouse))
    try:
        connection.execute("begin transaction")
        connection.execute("create schema if not exists raw")
        counts = {}
        for table, columns in TABLE_SCHEMAS.items():
            path = (processed / f"{table}.parquet").resolve().as_posix()
            select_columns = ", ".join(
                f'cast("{name}" as {data_type}) as "{name}"'
                for name, data_type in columns
            )
            connection.execute(
                f'create or replace table raw."{table}" as '
                f"select {select_columns} from read_parquet(?)",
                [path],
            )
            counts[table] = connection.execute(
                f'select count(*) from raw."{table}"'
            ).fetchone()[0]
        connection.execute("commit")
    except Exception:
        connection.execute("rollback")
        raise
    finally:
        connection.close()

    summary_path = root / "evidence" / "03_data_ingestion" / "ingestion_summary.json"
    source_run_id = None
    if summary_path.is_file():
        source_run_id = json.loads(summary_path.read_text(encoding="utf-8")).get(
            "run_id"
        )
    return {
        "warehouse": warehouse.relative_to(root).as_posix(),
        "source_run_id": source_run_id,
        "record_counts": counts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    result = load_sources(args.root)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
