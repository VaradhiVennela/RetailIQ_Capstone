"""Package verified synthetic RetailIQ inputs and outputs for manual OneLake upload."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

import pyarrow as pa
from pyarrow import parquet

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ingestion.config import BASELINE_COUNTS, BASELINE_TOTALS, TABLE_COLUMNS
from scripts.export_gold import DATASETS as GOLD_DATASETS

BRONZE_TABLES = ("customers", "products", "returns")
SQLITE_TABLE_ORDER = BRONZE_TABLES

CSV_SCHEMAS: dict[str, tuple[tuple[str, str], ...]] = {
    "sales": (
        ("sale_id", "string"),
        ("customer_id", "string"),
        ("product_id", "string"),
        ("sale_date", "date"),
        ("quantity", "int64"),
        ("unit_price", "decimal(18,2)"),
        ("gross_amount", "decimal(18,2)"),
        ("payment_method", "string"),
    ),
    "customers": (
        ("customer_id", "string"),
        ("customer_segment", "string"),
        ("city", "string"),
        ("region", "string"),
        ("join_date", "date"),
    ),
    "products": (
        ("product_id", "string"),
        ("product_name", "string"),
        ("category", "string"),
        ("unit_price", "decimal(18,2)"),
        ("unit_cost", "decimal(18,2)"),
    ),
    "returns": (
        ("return_id", "string"),
        ("sale_id", "string"),
        ("return_date", "date"),
        ("return_quantity", "int64"),
        ("refund_amount", "decimal(18,2)"),
        ("return_reason", "string"),
    ),
}


class PreparationError(ValueError):
    """Raised when source data or successful-run provenance cannot be verified."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _schema_dict(schema: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    return [
        {"name": name, "type": data_type, "nullable": True}
        for name, data_type in schema
    ]


def _arrow_schema(path: Path) -> list[dict[str, Any]]:
    try:
        arrow_schema = parquet.read_schema(path)
    except (OSError, pa.ArrowException) as error:
        raise PreparationError(f"Could not read Parquet schema {path}: {error}") from error
    return [
        {
            "name": field.name,
            "type": str(field.type),
            "nullable": field.nullable,
        }
        for field in arrow_schema
    ]


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PreparationError(f"Required {label} is missing: {path}") from error
    except json.JSONDecodeError as error:
        raise PreparationError(f"Required {label} is invalid JSON: {path}") from error
    if not isinstance(value, dict):
        raise PreparationError(f"Required {label} must contain a JSON object.")
    return value


def _verify_successful_run(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    gold_manifest = _read_json(root / "data" / "gold" / "manifest.json", "Gold manifest")
    ingestion = _read_json(
        root / "evidence" / "03_data_ingestion" / "ingestion_summary.json",
        "ingestion summary",
    )
    reconciliation = _read_json(
        root / "evidence" / "05_dbt_modelling" / "warehouse_reconciliation.json",
        "warehouse reconciliation",
    )

    pipeline_run_id = gold_manifest.get("pipeline_run_id")
    source_run_id = gold_manifest.get("source_run_id")
    if not isinstance(pipeline_run_id, str) or not pipeline_run_id:
        raise PreparationError("Gold manifest has no successful orchestration run ID.")
    if ingestion.get("run_id") != source_run_id:
        raise PreparationError("Gold manifest does not match the current ingestion run.")
    if reconciliation.get("source_run_id") != source_run_id:
        raise PreparationError("Warehouse reconciliation is from a different source run.")
    if ingestion.get("pipeline_status") != "completed":
        raise PreparationError("Current ingestion run did not complete successfully.")
    if (
        ingestion.get("source_counts") != BASELINE_COUNTS
        or ingestion.get("accepted_counts") != BASELINE_COUNTS
        or ingestion.get("rejected_counts") != {name: 0 for name in BASELINE_COUNTS}
        or ingestion.get("baseline_reconciliation", {}).get("matches") is not True
    ):
        raise PreparationError("Ingestion counts or baseline reconciliation did not pass.")
    if reconciliation.get("pipeline_status") != "passed":
        raise PreparationError("Warehouse reconciliation did not pass.")
    if reconciliation.get("financial_totals") != BASELINE_TOTALS:
        raise PreparationError("Warehouse financial totals do not match the baseline.")

    run_directory = root / "evidence" / "07_orchestration" / "runs"
    matching_reports = []
    for report_path in run_directory.glob(f"*{pipeline_run_id}*.json"):
        report = _read_json(report_path, "orchestration run report")
        if report.get("pipeline_run_id") == pipeline_run_id:
            matching_reports.append((report_path, report))
    if len(matching_reports) != 1:
        raise PreparationError(
            "Gold manifest must map to exactly one orchestration run report."
        )
    report_path, run_report = matching_reports[0]
    if (
        run_report.get("overall_pipeline_status") != "completed"
        or run_report.get("gold_manifest_published") is not True
        or run_report.get("gold_manifest_path") != "data/gold/manifest.json"
        or run_report.get("source_run_id") != source_run_id
        or run_report.get("source_record_counts") != BASELINE_COUNTS
        or run_report.get("financial_reconciliation", {}).get("status") != "passed"
        or run_report.get("financial_reconciliation", {}).get("financial_totals")
        != BASELINE_TOTALS
    ):
        raise PreparationError(
            f"Data Engineering run {pipeline_run_id} is not a successful Gold-producing run."
        )

    datasets = gold_manifest.get("datasets")
    if not isinstance(datasets, dict) or set(datasets) != set(GOLD_DATASETS):
        raise PreparationError("Gold manifest does not contain the expected nine datasets.")
    for dataset_name in GOLD_DATASETS:
        entry = datasets[dataset_name]
        expected_path = PurePosixPath("data") / "gold" / f"{dataset_name}.parquet"
        if PurePosixPath(str(entry.get("path", ""))) != expected_path:
            raise PreparationError(f"Gold manifest path is invalid for {dataset_name}.")
        if run_report.get("output_record_counts", {}).get(dataset_name) != entry.get(
            "record_count"
        ):
            raise PreparationError(
                f"Successful run report count does not match Gold {dataset_name}."
            )
    return gold_manifest, ingestion, {
        "run_report_path": report_path.relative_to(root).as_posix(),
        "run_report": run_report,
        "reconciliation": reconciliation,
    }


def _write_sqlite_table_csv(
    connection: sqlite3.Connection,
    table_name: str,
    destination: Path,
) -> int:
    expected_columns = TABLE_COLUMNS[table_name]
    actual_columns = tuple(
        row[1] for row in connection.execute(f'PRAGMA table_info("{table_name}")')
    )
    if actual_columns != expected_columns:
        raise PreparationError(
            f"SQLite table {table_name!r} has unexpected columns: {actual_columns}"
        )
    query_columns = ", ".join(f'"{column}"' for column in expected_columns)
    count = 0
    with destination.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(expected_columns)
        cursor = connection.execute(
            f'SELECT {query_columns} FROM "{table_name}" ORDER BY rowid'
        )
        for row in cursor:
            writer.writerow(row)
            count += 1
    return count


def _read_raw_counts_and_totals(root: Path) -> tuple[dict[str, int], dict[str, str]]:
    sales_path = root / "data" / "raw" / "sales.csv"
    database_path = root / "data" / "raw" / "retail_operations.db"
    if not sales_path.is_file() or not database_path.is_file():
        raise PreparationError("Original synthetic sales CSV or SQLite database is missing.")

    gross = Decimal("0.00")
    sale_prices: dict[str, Decimal] = {}
    with sales_path.open("r", newline="", encoding="utf-8-sig") as sales_file:
        reader = csv.DictReader(sales_file)
        if tuple(reader.fieldnames or ()) != TABLE_COLUMNS["sales"]:
            raise PreparationError("Original sales CSV schema does not match the expected schema.")
        sales_count = 0
        for row in reader:
            quantity = int(row["quantity"])
            unit_price = Decimal(row["unit_price"])
            gross_amount = Decimal(row["gross_amount"])
            if quantity <= 0 or gross_amount != unit_price * quantity:
                raise PreparationError(f"Invalid source sale amount for {row['sale_id']}.")
            gross += gross_amount
            sale_prices[row["sale_id"]] = unit_price
            sales_count += 1

    totals = {"refunds": Decimal("0.00")}
    counts = {"sales": sales_count}
    try:
        with closing(sqlite3.connect(str(database_path))) as connection:
            for table_name in SQLITE_TABLE_ORDER:
                actual_columns = tuple(
                    row[1]
                    for row in connection.execute(f'PRAGMA table_info("{table_name}")')
                )
                if actual_columns != TABLE_COLUMNS[table_name]:
                    raise PreparationError(
                        f"SQLite table {table_name!r} has unexpected columns: {actual_columns}"
                    )
                counts[table_name] = connection.execute(
                    f'SELECT COUNT(*) FROM "{table_name}"'
                ).fetchone()[0]
            cursor = connection.execute(
                "SELECT return_id, sale_id, return_quantity, refund_amount FROM returns"
            )
            returned_sale_ids: set[str] = set()
            for return_id, sale_id, quantity, refund_amount in cursor:
                if sale_id not in sale_prices:
                    raise PreparationError(f"Return {return_id} references an unknown sale.")
                if sale_id in returned_sale_ids:
                    raise PreparationError("Raw returns do not reference distinct sales.")
                returned_sale_ids.add(sale_id)
                expected_refund = sale_prices[sale_id] * quantity
                if Decimal(refund_amount) != expected_refund:
                    raise PreparationError(f"Invalid source refund amount for {return_id}.")
                totals["refunds"] += Decimal(refund_amount)
    except sqlite3.Error as error:
        raise PreparationError(f"Could not read the original SQLite source: {error}") from error

    totals["gross_revenue"] = gross
    totals["net_revenue"] = gross - totals["refunds"]
    serialized_totals = {name: f"{value:.2f}" for name, value in totals.items()}
    return counts, serialized_totals


def _canonical_record(table_name: str, record: dict[str, Any]) -> tuple[Any, ...]:
    date_columns = {"sale_date", "join_date", "return_date"}
    integer_columns = {"quantity", "return_quantity"}
    money_columns = {"unit_price", "unit_cost", "gross_amount", "refund_amount"}
    canonical = []
    for column in TABLE_COLUMNS[table_name]:
        value = record[column]
        if value is None:
            canonical.append(None)
        elif column in date_columns:
            canonical.append(value.isoformat() if hasattr(value, "isoformat") else str(value))
        elif column in integer_columns:
            canonical.append(int(value))
        elif column in money_columns:
            canonical.append(Decimal(str(value)))
        else:
            canonical.append(str(value))
    return tuple(canonical)


def _verify_source_records_match_silver(root: Path) -> dict[str, bool]:
    sales_path = root / "data" / "raw" / "sales.csv"
    database_path = root / "data" / "raw" / "retail_operations.db"
    source_records: dict[str, list[dict[str, Any]]] = {}
    with sales_path.open("r", newline="", encoding="utf-8-sig") as sales_file:
        reader = csv.DictReader(sales_file)
        source_records["sales"] = list(reader)

    try:
        with closing(sqlite3.connect(str(database_path))) as connection:
            for table_name in SQLITE_TABLE_ORDER:
                columns = TABLE_COLUMNS[table_name]
                query_columns = ", ".join(f'"{column}"' for column in columns)
                rows = connection.execute(
                    f'SELECT {query_columns} FROM "{table_name}" ORDER BY rowid'
                )
                source_records[table_name] = [
                    dict(zip(columns, row, strict=True)) for row in rows
                ]
    except sqlite3.Error as error:
        raise PreparationError(
            f"Could not compare original source rows with Silver references: {error}"
        ) from error

    checks = {}
    for table_name in ("sales", "customers", "products", "returns"):
        silver_path = root / "data" / "processed" / f"{table_name}.parquet"
        if not silver_path.is_file():
            raise PreparationError(f"Validated Silver reference is missing: {silver_path}")
        try:
            table = parquet.read_table(silver_path)
        except (OSError, pa.ArrowException) as error:
            raise PreparationError(
                f"Could not read validated Silver reference {silver_path}: {error}"
            ) from error
        if tuple(table.column_names) != TABLE_COLUMNS[table_name]:
            raise PreparationError(
                f"Silver reference {table_name} has an unexpected schema."
            )
        silver_records = table.to_pylist()
        source_multiset = Counter(
            _canonical_record(table_name, row)
            for row in source_records[table_name]
        )
        silver_multiset = Counter(
            _canonical_record(table_name, row) for row in silver_records
        )
        checks[table_name] = source_multiset == silver_multiset
        if not checks[table_name]:
            raise PreparationError(
                f"Original {table_name} records do not match the validated Silver reference."
            )
    return checks


def _parquet_count(path: Path) -> int:
    try:
        return parquet.ParquetFile(path).metadata.num_rows
    except (OSError, pa.ArrowException) as error:
        raise PreparationError(f"Could not read Parquet file {path}: {error}") from error


def _sum_parquet_column(path: Path, column: str) -> Decimal:
    try:
        table = parquet.read_table(path, columns=[column])
        total = sum(
            (value for value in table.column(column).to_pylist()),
            Decimal("0.00"),
        )
    except (OSError, pa.ArrowException) as error:
        raise PreparationError(
            f"Could not read monetary values from {path}: {error}"
        ) from error
    return total


def _gold_fact_totals(gold_dir: Path) -> dict[str, str]:
    gross = _sum_parquet_column(gold_dir / "fact_sales.parquet", "gross_revenue")
    refunds = _sum_parquet_column(gold_dir / "fact_returns.parquet", "refund_amount")
    return {
        "gross_revenue": f"{gross:.2f}",
        "refunds": f"{refunds:.2f}",
        "net_revenue": f"{gross - refunds:.2f}",
    }


def _file_entry(
    path: Path,
    *,
    layer: str,
    source: str,
    file_name: str,
    output_path: str,
    record_count: int,
    schema: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "layer": layer,
        "file_name": file_name,
        "path": output_path,
        "source": source,
        "sha256": _sha256(path),
        "record_count": record_count,
        "schema": schema,
    }


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def prepare_fabric_upload(root: Path = ROOT) -> dict[str, Any]:
    """Prepare and verify the local upload package without contacting Fabric."""
    root = root.resolve()
    upload_dir = root / "data" / "fabric_upload"
    staging_dir = upload_dir / f".staging-{uuid4().hex}"
    bronze_dir = staging_dir / "bronze"
    silver_dir = staging_dir / "silver_reference"
    gold_dir = staging_dir / "gold"
    evidence_path = root / "evidence" / "06_fabric_medallion" / "fabric_upload_manifest.json"
    gold_manifest, ingestion, provenance = _verify_successful_run(root)
    raw_counts, raw_totals = _read_raw_counts_and_totals(root)
    source_reference_checks = _verify_source_records_match_silver(root)
    if raw_counts != BASELINE_COUNTS:
        raise PreparationError(f"Raw source record counts do not match baseline: {raw_counts}")
    if raw_totals != BASELINE_TOTALS:
        raise PreparationError(f"Raw source financial totals do not match baseline: {raw_totals}")

    staging_dir.mkdir(parents=True)
    bronze_dir.mkdir()
    silver_dir.mkdir()
    gold_dir.mkdir()
    files: list[dict[str, Any]] = []
    source_to_output: dict[str, list[str]] = {}
    publication_started = False
    package_published = False
    package_manifest = upload_dir / "manifest.json"
    try:
        source_sales = root / "data" / "raw" / "sales.csv"
        staged_sales = bronze_dir / "sales.csv"
        shutil.copyfile(source_sales, staged_sales)
        with staged_sales.open("r", newline="", encoding="utf-8-sig") as source_file:
            sales_count = sum(1 for _ in csv.DictReader(source_file))
        if _sha256(source_sales) != _sha256(staged_sales):
            raise PreparationError("Bronze sales.csv is not a byte-for-byte source copy.")
        files.append(
            _file_entry(
                staged_sales,
                layer="bronze",
                source="data/raw/sales.csv",
                file_name=staged_sales.name,
                output_path="bronze/sales.csv",
                record_count=sales_count,
                schema=_schema_dict(CSV_SCHEMAS["sales"]),
            )
        )
        source_to_output["data/raw/sales.csv"] = ["bronze/sales.csv"]

        database_path = root / "data" / "raw" / "retail_operations.db"
        with closing(sqlite3.connect(str(database_path))) as connection:
            for table_name in SQLITE_TABLE_ORDER:
                output_path = bronze_dir / f"{table_name}.csv"
                row_count = _write_sqlite_table_csv(
                    connection, table_name, output_path
                )
                if row_count != raw_counts[table_name]:
                    raise PreparationError(
                        f"Bronze {table_name} count differs from the original database."
                    )
                files.append(
                    _file_entry(
                        output_path,
                        layer="bronze",
                        source=f"data/raw/retail_operations.db#{table_name}",
                        file_name=output_path.name,
                        output_path=f"bronze/{output_path.name}",
                        record_count=row_count,
                        schema=_schema_dict(CSV_SCHEMAS[table_name]),
                    )
                )
                source_to_output[
                    f"data/raw/retail_operations.db#{table_name}"
                ] = [f"bronze/{output_path.name}"]

        silver_totals = {"gross_revenue": Decimal("0.00"), "refunds": Decimal("0.00")}
        for table_name in ("sales", "customers", "products", "returns"):
            source_path = root / "data" / "processed" / f"{table_name}.parquet"
            destination = silver_dir / source_path.name
            if not source_path.is_file():
                raise PreparationError(f"Validated Silver reference is missing: {source_path}")
            shutil.copyfile(source_path, destination)
            row_count = _parquet_count(destination)
            if row_count != BASELINE_COUNTS[table_name]:
                raise PreparationError(
                    f"Silver reference {table_name} has {row_count} rows, expected "
                    f"{BASELINE_COUNTS[table_name]}."
                )
            arrow_schema = _arrow_schema(destination)
            actual_columns = tuple(field["name"] for field in arrow_schema)
            if actual_columns != TABLE_COLUMNS[table_name]:
                raise PreparationError(
                    f"Silver reference {table_name} schema differs from the expected columns."
                )
            if table_name == "sales":
                silver_totals["gross_revenue"] = _sum_parquet_column(
                    destination, "gross_amount"
                )
            elif table_name == "returns":
                silver_totals["refunds"] = _sum_parquet_column(
                    destination, "refund_amount"
                )
            files.append(
                _file_entry(
                    destination,
                    layer="silver_reference",
                    source=f"data/processed/{table_name}.parquet",
                    file_name=destination.name,
                    output_path=f"silver_reference/{destination.name}",
                    record_count=row_count,
                    schema=arrow_schema,
                )
            )
            source_to_output[f"data/processed/{table_name}.parquet"] = [
                f"silver_reference/{destination.name}"
            ]
        silver_totals["net_revenue"] = (
            silver_totals["gross_revenue"] - silver_totals["refunds"]
        )
        serialized_silver_totals = {
            name: f"{value:.2f}" for name, value in silver_totals.items()
        }
        if serialized_silver_totals != BASELINE_TOTALS:
            raise PreparationError(
                f"Validated Silver financial totals do not match baseline: "
                f"{serialized_silver_totals}"
            )

        output_gold_counts: dict[str, int] = {}
        for dataset_name in GOLD_DATASETS:
            manifest_entry = gold_manifest["datasets"][dataset_name]
            source_path = root / "data" / "gold" / f"{dataset_name}.parquet"
            destination = gold_dir / source_path.name
            if not source_path.is_file():
                raise PreparationError(f"Validated dbt Gold export is missing: {source_path}")
            shutil.copyfile(source_path, destination)
            row_count = _parquet_count(destination)
            if row_count != manifest_entry["record_count"]:
                raise PreparationError(
                    f"Gold export {dataset_name} count differs from its manifest."
                )
            arrow_schema = _arrow_schema(destination)
            declared_columns = [
                column["name"] for column in manifest_entry.get("schema", [])
            ]
            if tuple(field["name"] for field in arrow_schema) != tuple(declared_columns):
                raise PreparationError(
                    f"Gold export {dataset_name} physical schema differs from its manifest."
                )
            output_gold_counts[dataset_name] = row_count
            files.append(
                _file_entry(
                    destination,
                    layer="gold",
                    source=f"data/gold/{dataset_name}.parquet",
                    file_name=destination.name,
                    output_path=f"gold/{destination.name}",
                    record_count=row_count,
                    schema=arrow_schema,
                )
            )
            source_to_output[f"data/gold/{dataset_name}.parquet"] = [
                f"gold/{destination.name}"
            ]

        gold_totals = _gold_fact_totals(gold_dir)
        if gold_totals != BASELINE_TOTALS or gold_manifest.get(
            "financial_totals"
        ) != gold_totals:
            raise PreparationError(
                f"Gold fact totals do not match baseline or the Gold manifest: {gold_totals}"
            )
        reconciliation_checks = {
            "source_counts_match_baseline": raw_counts == BASELINE_COUNTS,
            "source_records_match_silver_reference": source_reference_checks,
            "silver_counts_match_baseline": {
                name: _parquet_count(silver_dir / f"{name}.parquet")
                == BASELINE_COUNTS[name]
                for name in BASELINE_COUNTS
            },
            "gold_counts_match_successful_run": {
                name: output_gold_counts[name]
                == provenance["run_report"]["output_record_counts"][name]
                for name in GOLD_DATASETS
            },
            "source_financials_match_baseline": raw_totals == BASELINE_TOTALS,
            "silver_financials_match_baseline": serialized_silver_totals
            == BASELINE_TOTALS,
            "gold_financials_match_baseline": gold_totals == BASELINE_TOTALS,
            "ingestion_baseline_reconciled": ingestion.get(
                "baseline_reconciliation", {}
            ).get("matches")
            is True,
            "warehouse_reconciliation_passed": provenance["reconciliation"].get(
                "pipeline_status"
            )
            == "passed",
            "orchestration_run_completed": provenance["run_report"].get(
                "overall_pipeline_status"
            )
            == "completed",
        }
        all_checks_passed = all(
            value if isinstance(value, bool) else all(value.values())
            for value in reconciliation_checks.values()
        )
        if not all_checks_passed:
            raise PreparationError("One or more Fabric upload reconciliation checks failed.")

        generated_at = datetime.now(UTC).isoformat()
        manifest: dict[str, Any] = {
            "manifest_version": 1,
            "synthetic_data_classification": {
                "classification": "100% synthetic",
                "contains_real_personal_information": False,
                "description": (
                    "Deterministically generated RetailIQ capstone data; no real "
                    "customer or retailer records are included."
                ),
            },
            "source_pipeline_run_id": gold_manifest["pipeline_run_id"],
            "source_ingestion_run_id": gold_manifest["source_run_id"],
            "source_dbt_invocation_id": gold_manifest.get("dbt_invocation_id"),
            "source_orchestration_report": provenance["run_report_path"],
            "generated_at_utc": generated_at,
            "pipeline_status": "completed",
            "record_counts": {
                "bronze": raw_counts,
                "silver_reference": BASELINE_COUNTS,
                "gold": output_gold_counts,
            },
            "source_to_output_mapping": source_to_output,
            "financial_reconciliation": {
                "status": "passed",
                "expected_baseline": BASELINE_TOTALS,
                "actual": {
                    "original_bronze_sources": raw_totals,
                    "validated_silver_reference": serialized_silver_totals,
                    "dbt_gold_facts": gold_totals,
                },
                "checks": reconciliation_checks,
            },
            "files": sorted(files, key=lambda entry: entry["path"]),
        }
        staged_manifest = staging_dir / "manifest.json"
        staged_manifest.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        upload_dir.mkdir(parents=True, exist_ok=True)
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        evidence_temporary = evidence_path.with_name(
            f".{evidence_path.name}.{uuid4().hex}.tmp"
        )
        evidence_temporary.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if package_manifest.exists():
            package_manifest.unlink()
        publication_started = True
        for layer_name in ("bronze", "silver_reference", "gold"):
            target_layer = upload_dir / layer_name
            target_layer.mkdir(parents=True, exist_ok=True)
            for source_file in sorted((staging_dir / layer_name).iterdir()):
                os.replace(source_file, target_layer / source_file.name)
        os.replace(staged_manifest, package_manifest)
        os.replace(evidence_temporary, evidence_path)
        package_published = True
        return manifest
    finally:
        if (
            publication_started
            and not package_published
            and package_manifest.exists()
        ):
            package_manifest.unlink()
        if "evidence_temporary" in locals() and evidence_temporary.exists():
            evidence_temporary.unlink()
        if staging_dir.exists():
            shutil.rmtree(staging_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        manifest = prepare_fabric_upload(args.root)
    except (OSError, sqlite3.Error, PreparationError) as error:
        print(f"Fabric upload preparation failed: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "status": manifest["pipeline_status"],
                "source_pipeline_run_id": manifest["source_pipeline_run_id"],
                "record_counts": manifest["record_counts"],
                "financial_reconciliation": manifest["financial_reconciliation"],
                "manifest_path": "data/fabric_upload/manifest.json",
                "evidence_path": (
                    "evidence/06_fabric_medallion/fabric_upload_manifest.json"
                ),
                "file_count": len(manifest["files"]),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
