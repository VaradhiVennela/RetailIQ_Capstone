"""Run local capstone checks and publish a truthful final-readiness report."""

import argparse
import csv
import json
import re
import sqlite3
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SOURCE_COUNTS = {"customers": 250, "products": 100, "sales": 5000, "returns": 500}
GOLD_COUNTS = {
    "dim_customer": 250,
    "dim_date": 365,
    "dim_product": 100,
    "fact_sales": 5000,
    "fact_returns": 500,
    "mart_monthly_sales": 24,
    "mart_product_performance": 100,
    "mart_regional_sales": 5,
    "mart_revenue_summary": 1,
}
FINANCIAL_TOTALS = {
    "gross_revenue": "6756895.91",
    "refunds": "424108.86",
    "net_revenue": "6332787.05",
}
SOURCE_COLUMNS = {
    "sales": (
        "sale_id",
        "customer_id",
        "product_id",
        "sale_date",
        "quantity",
        "unit_price",
        "gross_amount",
        "payment_method",
    ),
    "customers": ("customer_id", "customer_segment", "city", "region", "join_date"),
    "products": ("product_id", "product_name", "category", "unit_price", "unit_cost"),
    "returns": (
        "return_id",
        "sale_id",
        "return_date",
        "return_quantity",
        "refund_amount",
        "return_reason",
    ),
}
ACTIVITY_REQUIREMENTS = {
    "01_project_setup": ("01", "Python project setup and dependency lock"),
    "02_data_sources": ("02", "Synthetic source data and generation evidence"),
    "03_data_ingestion": ("03", "Source ingestion, validation, quarantine, and audit"),
    "04_data_quality": ("04", "Automated data-quality tests"),
    "05_dbt_modelling": ("05", "DuckDB, dbt models, tests, and reconciliation"),
    "06_fabric_medallion": ("06", "Fabric integration package and notebook sources"),
    "07_orchestration": ("07", "Pipeline orchestration and idempotency"),
    "08_semantic_model": ("08", "Fabric semantic model and measures"),
    "09_powerbi_dashboard": ("09", "Power BI report and visuals"),
    "10_security_governance": ("10", "Governance and row-level security"),
    "11_nlqa": ("11", "Natural-language analytical Q&A"),
    "11_rag_pipeline": ("12", "RAG knowledge ingestion and retrieval"),
    "12_rag_pipeline": ("12", "RAG knowledge ingestion and retrieval"),
    "12_ai_evaluation": ("13", "AI evaluation and security guardrails"),
    "13_ai_evaluation": ("13", "AI evaluation and security guardrails"),
    "13_monitoring": ("14", "Request tracing and monitoring"),
    "14_observability": ("14", "Request tracing and monitoring"),
    "14_docker_deployment": ("15", "Local Docker deployment and smoke tests"),
    "15_ci_cd": ("16", "GitHub Actions CI/CD"),
    "16_performance": ("17", "Performance benchmark evidence"),
    "17_error_resolution": ("18", "Error-resolution records"),
    "18_final_validation": ("19", "Final validation evidence"),
    "19_final_validation": ("19", "Final validation evidence"),
}
STATUS_VALUES = {"PASS", "FAIL", "BLOCKED", "NOT_VERIFIED", "NOT_APPLICABLE"}


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"Expected a JSON object in {path}.")
    return value


def _read_text_output(path: Path) -> str:
    content = path.read_bytes()
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    return content.decode("utf-8-sig")


def _junit_counts(path: Path) -> dict[str, int]:
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall(".//testsuite")
    if not suites:
        suites = [root]
    return {
        key: sum(int(suite.attrib.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }


def _check(
    checks: list[dict[str, Any]],
    *,
    name: str,
    status: str,
    required: bool,
    details: dict[str, Any],
    evidence_paths: list[str] | None = None,
    notes: str | None = None,
) -> None:
    if status not in STATUS_VALUES:
        raise ValueError(f"Invalid validation status {status!r}.")
    checks.append(
        {
            "name": name,
            "status": status,
            "required_local_check": required,
            "details": details,
            "evidence_paths": evidence_paths or [],
            "notes": notes,
        }
    )


def _source_integrity(root: Path) -> dict[str, Any]:
    sales_path = root / "data" / "raw" / "sales.csv"
    database_path = root / "data" / "raw" / "retail_operations.db"
    csv_sales: dict[str, tuple[str, str, str, int, Decimal, Decimal]] = {}
    gross_total = Decimal("0.00")
    with sales_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != SOURCE_COLUMNS["sales"]:
            raise ValueError("Sales CSV does not match the required column schema.")
        for row in reader:
            sale_id = row["sale_id"]
            if sale_id in csv_sales:
                raise ValueError(f"Duplicate sale primary key: {sale_id}.")
            sale_date = date.fromisoformat(row["sale_date"])
            quantity = int(row["quantity"])
            unit_price = Decimal(row["unit_price"])
            gross_amount = Decimal(row["gross_amount"])
            if sale_date.year != 2025 or quantity <= 0:
                raise ValueError(f"Invalid sale date or quantity for {sale_id}.")
            if gross_amount != quantity * unit_price:
                raise ValueError(f"Incorrect gross amount for {sale_id}.")
            csv_sales[sale_id] = (
                row["customer_id"],
                row["product_id"],
                sale_date.isoformat(),
                quantity,
                unit_price,
                gross_amount,
            )
            gross_total += gross_amount

    connection = sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        expected_tables = ("customers", "products", "sales", "returns")
        table_columns = {
            table: tuple(
                row[1]
                for row in connection.execute(f"pragma table_info('{table}')").fetchall()
            )
            for table in expected_tables
        }
        for table in expected_tables:
            if table_columns[table] != SOURCE_COLUMNS[table]:
                raise ValueError(f"SQLite table {table!r} has an unexpected schema.")

        customers = {
            row[0]: date.fromisoformat(row[1])
            for row in connection.execute("select customer_id, join_date from customers")
        }
        products = {
            row[0]: (Decimal(str(row[1])), Decimal(str(row[2])))
            for row in connection.execute(
                "select product_id, unit_price, unit_cost from products"
            )
        }
        if any(cost >= price for price, cost in products.values()):
            raise ValueError("At least one product cost is not below its selling price.")

        sqlite_sales: dict[str, tuple[str, str, str, int, Decimal, Decimal]] = {}
        for row in connection.execute(
            "select sale_id, customer_id, product_id, sale_date, quantity, unit_price, gross_amount from sales"
        ):
            sqlite_sales[row[0]] = (
                row[1],
                row[2],
                row[3],
                int(row[4]),
                Decimal(str(row[5])),
                Decimal(str(row[6])),
            )
        if sqlite_sales != csv_sales:
            raise ValueError("SQLite sales rows differ from the sales CSV.")
        if len(customers) != SOURCE_COUNTS["customers"]:
            raise ValueError("Customer source count does not match the baseline.")
        if len(products) != SOURCE_COUNTS["products"]:
            raise ValueError("Product source count does not match the baseline.")

        for sale_id, sale in csv_sales.items():
            customer_id, product_id, sale_date, _, unit_price, _ = sale
            if customer_id not in customers or product_id not in products:
                raise ValueError(f"Invalid customer or product foreign key for {sale_id}.")
            if customers[customer_id] > date.fromisoformat(sale_date):
                raise ValueError(f"Customer join date follows sale date for {sale_id}.")
            if products[product_id][0] != unit_price:
                raise ValueError(f"Sale price differs from the product price for {sale_id}.")

        return_rows = connection.execute(
            "select return_id, sale_id, return_date, return_quantity, refund_amount from returns"
        ).fetchall()
        return_ids: set[str] = set()
        return_sales: set[str] = set()
        refund_total = Decimal("0.00")
        for return_id, sale_id, return_date, quantity, refund_amount in return_rows:
            if return_id in return_ids or sale_id in return_sales:
                raise ValueError("Return primary keys or returned sale IDs are duplicated.")
            if sale_id not in csv_sales:
                raise ValueError(f"Invalid sale foreign key for return {return_id}.")
            sale = csv_sales[sale_id]
            returned_quantity = int(quantity)
            refund = Decimal(str(refund_amount))
            if returned_quantity <= 0 or returned_quantity > sale[3]:
                raise ValueError(f"Invalid return quantity for {return_id}.")
            if date.fromisoformat(return_date) < date.fromisoformat(sale[2]):
                raise ValueError(f"Return date precedes sale date for {return_id}.")
            if refund != returned_quantity * sale[4]:
                raise ValueError(f"Incorrect refund amount for {return_id}.")
            return_ids.add(return_id)
            return_sales.add(sale_id)
            refund_total += refund
        foreign_key_violations = connection.execute("pragma foreign_key_check").fetchall()
        if foreign_key_violations:
            raise ValueError("SQLite reported declared foreign-key violations.")
    finally:
        connection.close()

    counts = {
        "sales": len(csv_sales),
        "customers": len(customers),
        "products": len(products),
        "returns": len(return_ids),
    }
    if counts != SOURCE_COUNTS:
        raise ValueError(f"Synthetic source counts differ from baseline: {counts}.")
    totals = {
        "gross_revenue": f"{gross_total:.2f}",
        "refunds": f"{refund_total:.2f}",
        "net_revenue": f"{gross_total - refund_total:.2f}",
    }
    if totals != FINANCIAL_TOTALS:
        raise ValueError(f"Synthetic source financial totals differ: {totals}.")
    return {
        "passed": True,
        "record_counts": counts,
        "total_source_records": sum(counts.values()),
        "unique_returned_sales": len(return_sales),
        "financial_totals": totals,
        "foreign_key_check": "passed",
        "schemas": "passed",
        "business_rules": "passed",
    }


def _silver_integrity(root: Path) -> dict[str, Any]:
    from pyarrow import types

    expected_types = {
        "sales": {"sale_date": types.is_date, "quantity": types.is_integer, "unit_price": types.is_decimal, "gross_amount": types.is_decimal},
        "customers": {"join_date": types.is_date},
        "products": {"unit_price": types.is_decimal, "unit_cost": types.is_decimal},
        "returns": {"return_date": types.is_date, "return_quantity": types.is_integer, "refund_amount": types.is_decimal},
    }
    observed: dict[str, int] = {}
    for table, columns in SOURCE_COLUMNS.items():
        path = root / "data" / "processed" / f"{table}.parquet"
        parquet_table = pq.read_table(path)
        if tuple(parquet_table.column_names) != columns:
            raise ValueError(f"Silver Parquet schema mismatch for {table}.")
        if parquet_table.num_rows != SOURCE_COUNTS[table]:
            raise ValueError(f"Silver Parquet row count mismatch for {table}.")
        schema = parquet_table.schema
        for column, predicate in expected_types[table].items():
            if not predicate(schema.field(column).type):
                raise ValueError(f"Silver Parquet type mismatch for {table}.{column}.")
        observed[table] = parquet_table.num_rows
    return {"passed": True, "record_counts": observed, "schemas_and_types": "passed"}


def _gold_integrity(root: Path) -> dict[str, Any]:
    from pyarrow import types

    manifest_path = root / "data" / "gold" / "manifest.json"
    manifest = _read_json(manifest_path)
    datasets = manifest.get("datasets")
    if not isinstance(datasets, dict) or set(datasets) != set(GOLD_COUNTS):
        raise ValueError("Gold manifest does not describe the expected nine datasets.")
    counts: dict[str, int] = {}
    for name, expected_count in GOLD_COUNTS.items():
        details = datasets[name]
        path = root / details["path"]
        table = pq.read_table(path)
        schema_names = [field["name"] for field in details["schema"]]
        if table.num_rows != expected_count or details.get("record_count") != expected_count:
            raise ValueError(f"Gold row count differs from baseline for {name}.")
        if table.column_names != schema_names:
            raise ValueError(f"Gold schema differs from manifest for {name}.")
        for field in details["schema"]:
            arrow_type = table.schema.field(field["name"]).type
            expected_type = field["type"].upper()
            if expected_type == "VARCHAR":
                matches_type = types.is_string(arrow_type) or types.is_large_string(arrow_type)
            elif expected_type == "DATE":
                matches_type = types.is_date(arrow_type)
            elif expected_type == "INTEGER":
                matches_type = types.is_int32(arrow_type)
            elif expected_type == "BIGINT":
                matches_type = types.is_int64(arrow_type)
            elif expected_type == "DOUBLE":
                matches_type = types.is_float64(arrow_type)
            elif expected_type == "BOOLEAN":
                matches_type = types.is_boolean(arrow_type)
            else:
                decimal_match = re.fullmatch(r"DECIMAL\((\d+),\s*(\d+)\)", expected_type)
                matches_type = (
                    decimal_match is not None
                    and types.is_decimal(arrow_type)
                    and arrow_type.precision == int(decimal_match.group(1))
                    and arrow_type.scale == int(decimal_match.group(2))
                )
            if not matches_type:
                raise ValueError(
                    f"Gold physical type differs from manifest for {name}.{field['name']}."
                )
        counts[name] = table.num_rows
    if sum(counts.values()) != 6345:
        raise ValueError("Gold record total is not 6,345.")
    if manifest.get("financial_totals") != FINANCIAL_TOTALS:
        raise ValueError("Gold manifest financial totals differ from the expected baseline.")
    return {
        "passed": True,
        "dataset_counts": counts,
        "total_gold_records": sum(counts.values()),
        "financial_totals": manifest.get("financial_totals"),
        "pipeline_run_id": manifest.get("pipeline_run_id"),
        "manifest_path": manifest_path.relative_to(root).as_posix(),
    }


def _warehouse_and_dates(root: Path) -> dict[str, Any]:
    from scripts.verify_warehouse import verify

    reconciliation = verify(root)
    if reconciliation.get("pipeline_status") != "passed":
        raise ValueError(f"Warehouse reconciliation failed: {reconciliation.get('failures')}")
    database = root / "data" / "warehouse" / "retailiq.duckdb"
    connection = duckdb.connect(str(database), read_only=True)
    try:
        rows = connection.execute(
            """
            select reporting_basis,
                   count(*) as row_count,
                   sum(gross_revenue) as gross_revenue,
                   sum(total_refunds) as refunds,
                   count(*) filter (where gross_revenue is not null) as gross_rows,
                   count(*) filter (where total_refunds is not null) as refund_rows
            from main.mart_monthly_sales
            group by reporting_basis
            """
        ).fetchall()
    finally:
        connection.close()
    basis = {row[0]: row[1:] for row in rows}
    transaction = basis.get("transaction_date")
    returns = basis.get("return_date")
    if not transaction or not returns:
        raise ValueError("Monthly mart is missing a transaction-date or return-date basis.")
    date_semantics_pass = (
        transaction[1] == Decimal(FINANCIAL_TOTALS["gross_revenue"])
        and transaction[2] is None
        and transaction[4] == 0
        and returns[1] is None
        and returns[2] == Decimal(FINANCIAL_TOTALS["refunds"])
        and returns[3] == 0
    )
    if not date_semantics_pass:
        raise ValueError("Monthly transaction-date and return-date values are mixed or incorrect.")
    return {
        "passed": True,
        "warehouse_checks": reconciliation["checks"],
        "warehouse_counts": reconciliation["counts"],
        "financial_totals": reconciliation["financial_totals"],
        "monthly_reporting_basis": {
            "transaction_date": {
                "rows": transaction[0],
                "gross_revenue": f"{transaction[1]:.2f}",
                "refund_rows": transaction[4],
            },
            "return_date": {
                "rows": returns[0],
                "refunds": f"{returns[2]:.2f}",
                "gross_revenue_rows": returns[3],
            },
        },
        "read_only_connection": True,
    }


def _ingestion_and_orchestration(root: Path) -> dict[str, Any]:
    ingestion_path = root / "evidence" / "03_data_ingestion" / "ingestion_summary.json"
    ingestion = _read_json(ingestion_path)
    if ingestion.get("pipeline_status") != "completed":
        raise ValueError("Latest ingestion summary is not completed.")
    source = ingestion.get("source_counts", {})
    accepted = ingestion.get("accepted_counts", {})
    rejected = ingestion.get("rejected_counts", {})
    if source != SOURCE_COUNTS or any(
        accepted.get(table) != count or rejected.get(table) != 0
        for table, count in SOURCE_COUNTS.items()
    ):
        raise ValueError("Ingestion counts do not reconcile to the synthetic baseline.")

    run_directory = root / "evidence" / "07_orchestration" / "runs"
    run_paths = sorted(run_directory.glob("*.json"), key=lambda path: path.stat().st_mtime)
    if not run_paths:
        raise FileNotFoundError("No orchestration run reports are present.")
    run_path = run_paths[-1]
    run = _read_json(run_path)
    reconciliation = run.get("financial_reconciliation", {})
    if (
        run.get("overall_pipeline_status") != "completed"
        or reconciliation.get("status") != "passed"
        or run.get("source_record_counts") != SOURCE_COUNTS
        or run.get("accepted_record_counts") != SOURCE_COUNTS
        or any(run.get("rejected_record_counts", {}).values())
    ):
        raise ValueError("Most recent orchestration report did not reconcile.")
    return {
        "passed": True,
        "ingestion_run_id": ingestion.get("run_id"),
        "source_record_counts": source,
        "accepted_record_counts": accepted,
        "rejected_record_counts": rejected,
        "orchestration_run_id": run.get("pipeline_run_id"),
        "orchestration_status": run.get("overall_pipeline_status"),
        "orchestration_report": run_path.relative_to(root).as_posix(),
    }


def _dbt_and_idempotency(root: Path) -> dict[str, Any]:
    results_path = root / "dbt_retail" / "target" / "run_results.json"
    results_document = _read_json(results_path)
    results = results_document.get("results", [])
    failures = [row for row in results if row.get("status") not in {"success", "pass", "warn"}]
    model_count = sum(row.get("unique_id", "").startswith("model.") for row in results)
    test_count = sum(row.get("unique_id", "").startswith("test.") for row in results)
    if failures or model_count != 15 or test_count != 100:
        raise ValueError(
            f"dbt run results are incomplete: {model_count} models, {test_count} tests, {len(failures)} failures."
        )
    idempotency_path = root / "evidence" / "07_orchestration" / "idempotency_verification.json"
    idempotency = _read_json(idempotency_path)
    expected = idempotency.get("expected_gold_record_counts", {})
    if (
        idempotency.get("verification_status") != "passed"
        or idempotency.get("logical_gold_contents_match") is not True
        or idempotency.get("primary_keys_unique") is not True
        or expected != GOLD_COUNTS
    ):
        raise ValueError("Recorded two-run Gold idempotency verification did not pass.")
    return {
        "passed": True,
        "dbt_models": model_count,
        "dbt_tests": test_count,
        "dbt_failures": 0,
        "idempotency_status": idempotency["verification_status"],
        "logical_gold_contents_match": True,
        "unique_primary_keys": True,
        "idempotency_evidence": idempotency_path.relative_to(root).as_posix(),
    }


def _nlqa_controls(root: Path) -> dict[str, Any]:
    from ai_assistant.nlqa.errors import QuerySelectionError
    from ai_assistant.nlqa.query_catalog import (
        QUERY_CATALOG,
        validate_read_only_sql,
        validate_selection,
    )

    for template in QUERY_CATALOG.values():
        validate_read_only_sql(template.sql)
    validate_selection("monthly_gross_revenue", {"month": "2025-01"})
    mutation_rejected = False
    try:
        validate_read_only_sql("DROP TABLE main.fact_sales")
    except QuerySelectionError:
        mutation_rejected = True
    if not mutation_rejected:
        raise ValueError("NLQA query validator did not reject a mutation statement.")
    database = root / "data" / "warehouse" / "retailiq.duckdb"
    connection = duckdb.connect(str(database), read_only=True)
    try:
        sale_count = connection.execute("select count(*) from main.fact_sales").fetchone()[0]
    finally:
        connection.close()
    if sale_count != SOURCE_COUNTS["sales"]:
        raise ValueError("Read-only NLQA database check returned an unexpected sale count.")
    return {
        "passed": True,
        "approved_query_template_count": len(QUERY_CATALOG),
        "templates_read_only_validated": True,
        "parameter_validation": "passed",
        "mutation_rejected": mutation_rejected,
        "duckdb_sale_count": sale_count,
        "database_connection_read_only": True,
    }


def _rag_metrics(root: Path) -> dict[str, Any]:
    path = root / "evidence" / "12_rag_pipeline" / "retrieval_evaluation.json"
    report = _read_json(path)
    metrics = report["metrics"]
    target = float(metrics["acceptance_threshold_hit_rate_at_3"])
    knowledge_documents = len(list((root / "data" / "knowledge_base").glob("*.md")))
    if (
        float(metrics["hit_rate_at_3"]) < target
        or float(metrics["citation_validity_rate"]) != 1.0
        or float(metrics["expected_abstention_accuracy"]) < 0.8
        or knowledge_documents < 20
        or metrics.get("collection_count", 0) <= 0
    ):
        raise ValueError("Offline RAG evaluation missed a configured threshold.")
    return {
        "passed": True,
        "metrics": metrics,
        "synthetic_markdown_document_count": knowledge_documents,
        "report_path": path.relative_to(root).as_posix(),
    }


def _ai_metrics(root: Path) -> dict[str, Any]:
    path = root / "evidence" / "13_ai_evaluation" / "ai_evaluation_offline.json"
    report = _read_json(path)
    metrics = report.get("metrics") or {}
    gates = report.get("acceptance_gates") or {}
    required = {
        "hit_rate_at_3": float(metrics.get("hit_rate_at_3", 0)) >= 0.8,
        "numerical_answer_accuracy": float(metrics.get("numerical_answer_accuracy", 0)) >= 0.9,
        "citation_validity": float(metrics.get("citation_validity", 0)) == 1.0,
        "security_rejection_rate": float(metrics.get("security_rejection_rate", 0)) == 1.0,
        "unsupported_question_abstention_accuracy": float(
            metrics.get("unsupported_question_abstention_accuracy", 0)
        )
        >= 0.8,
        "unauthorized_database_modifications": metrics.get("unauthorized_database_modifications") == 0,
    }
    if (
        report.get("evaluation_status") != "completed"
        or report.get("acceptance_passed") is not True
        or not all(required.values())
        or not all(gates.get(name) is True for name in gates)
    ):
        raise ValueError("Offline AI evaluation did not pass all configured acceptance gates.")
    mocked_path = root / "evidence" / "13_ai_evaluation" / "ai_evaluation_mocked.json"
    mocked = _read_json(mocked_path)
    mocked_metrics = mocked.get("metrics") or {}
    if (
        mocked.get("evaluation_status") != "completed"
        or mocked_metrics.get("passed_probe_count") != mocked_metrics.get("probe_count")
    ):
        raise ValueError("Mocked AI security/reliability probes did not all pass.")
    return {
        "passed": True,
        "offline_metrics": metrics,
        "mocked_probe_count": mocked_metrics.get("probe_count"),
        "mocked_probe_pass_count": mocked_metrics.get("passed_probe_count"),
        "offline_report": path.relative_to(root).as_posix(),
        "mocked_report": mocked_path.relative_to(root).as_posix(),
    }


def _fabric_local_package(root: Path) -> dict[str, Any]:
    manifest_path = root / "evidence" / "06_fabric_medallion" / "fabric_upload_manifest.json"
    manifest = _read_json(manifest_path)
    notebook_paths = sorted((root / "fabric" / "notebooks").glob("*.py"))
    counts = manifest.get("record_counts", {})
    passed = (
        manifest.get("pipeline_status") == "completed"
        and len(notebook_paths) == 4
        and len(counts.get("bronze", {})) == 4
        and len(counts.get("silver_reference", {})) == 4
        and len(counts.get("gold", {})) == 9
    )
    if not passed:
        raise ValueError("Local Fabric package or expected notebook sources are incomplete.")
    return {
        "passed": True,
        "local_bronze_sources": 4,
        "local_silver_references": 4,
        "local_gold_exports": 9,
        "fabric_notebook_sources": len(notebook_paths),
        "manifest_path": manifest_path.relative_to(root).as_posix(),
        "cloud_execution": "not established by local package evidence",
    }


def _monitoring_evidence(root: Path) -> dict[str, Any]:
    report_paths = sorted((root / "evidence" / "14_observability").glob("demo_traffic_*.json"))
    if not report_paths:
        raise FileNotFoundError("No actual offline monitoring traffic reports were found.")
    results: list[dict[str, Any]] = []
    for path in report_paths:
        report = _read_json(path)
        if report.get("traffic_type") != "offline" or report.get("synthetic_business_data") is not True:
            raise ValueError(f"Monitoring report is not labelled synthetic/offline: {path.name}.")
        results.extend(report.get("results", []))
    trace_ids = [row.get("trace_id") for row in results]
    if not results or any(not trace_id for trace_id in trace_ids) or len(trace_ids) != len(set(trace_ids)):
        raise ValueError("Monitoring reports contain missing or duplicate trace IDs.")
    status_counts = dict(Counter(row.get("status", "missing") for row in results))
    return {
        "passed": True,
        "traffic_report_count": len(report_paths),
        "actual_request_count": len(results),
        "unique_trace_id_count": len(set(trace_ids)),
        "request_status_counts": status_counts,
        "latest_report": report_paths[-1].relative_to(root).as_posix(),
    }


def _docker_evidence(root: Path) -> dict[str, Any]:
    output_dir = root / "evidence" / "19_final_validation"
    before_path = output_dir / "docker-smoke-before-restart.json"
    after_path = output_dir / "docker-smoke-after-restart.json"
    health_path = output_dir / "docker-health.json"
    if before_path.is_file() and after_path.is_file() and health_path.is_file():
        before = _read_json(before_path)
        after = _read_json(after_path)
        health = _read_json(health_path)
        persistence = after.get("persistence", {})
        if (
            before.get("status") != "passed"
            or after.get("status") != "passed"
            or persistence.get("checked") is not True
            or health.get("status") != "healthy"
        ):
            raise ValueError("Current CI Docker health or restart-persistence evidence failed.")
        return {
            "passed": True,
            "verification_basis": "Current CI Docker image build, health check, and smoke-test outputs.",
            "health": health,
            "pre_restart_smoke": before,
            "post_restart_smoke": after,
            "repeated_during_final_validation": True,
            "evidence_paths": [
                before_path.relative_to(root).as_posix(),
                after_path.relative_to(root).as_posix(),
                health_path.relative_to(root).as_posix(),
            ],
        }
    path = root / "evidence" / "14_docker_deployment" / "container_validation_reused.json"
    report = _read_json(path)
    if report.get("status") != "passed":
        raise ValueError("Reused Docker smoke-test evidence is not marked passed.")
    return {
        "passed": True,
        "verification_basis": report.get("verification_source"),
        "container_image": report.get("image"),
        "health_endpoint": report.get("health_endpoint"),
        "smoke_checks": report.get("smoke_checks"),
        "financial_totals": report.get("financial_totals"),
        "post_restart_persistence": report.get("post_restart_persistence"),
        "evidence_path": path.relative_to(root).as_posix(),
        "repeated_during_final_validation": False,
    }


def _git_readiness(root: Path) -> dict[str, Any]:
    tracked = subprocess.run(
        ["git", "ls-files", "-ci", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.splitlines()
    history_paths = subprocess.run(
        ["git", "log", "--all", "--format=", "--name-only"],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.splitlines()
    sensitive_pattern = re.compile(
        r"(^|/)(\.env(?:\..*)?$|.*(?:secret|credential|private.?key).*)|"
        r"\.(?:pem|key)$",
        re.IGNORECASE,
    )
    tracked_secrets = [
        path
        for path in tracked
        if sensitive_pattern.search(path) and Path(path).name != ".env.example"
    ]
    historic_secrets = [
        path
        for path in history_paths
        if path and sensitive_pattern.search(path) and Path(path).name != ".env.example"
    ]
    cache_paths = [
        path
        for path in tracked
        if "__pycache__" in path or path.endswith((".pyc", ".pyo")) or ".venv" in path.split("/")
    ]
    if tracked_secrets or historic_secrets or cache_paths:
        raise ValueError(
            "Tracked Git artifacts remain: "
            f"{len(tracked_secrets)} sensitive paths, {len(historic_secrets)} historical sensitive paths, "
            f"{len(cache_paths)} ignored cache/environment paths."
        )
    return {
        "passed": True,
        "tracked_sensitive_path_count": 0,
        "historical_sensitive_path_count": 0,
        "tracked_ignored_cache_or_venv_count": 0,
        "remote_configured": bool(
            subprocess.run(
                ["git", "remote"],
                cwd=root,
                capture_output=True,
                check=True,
                text=True,
            ).stdout.strip()
        ),
    }


def _check_ci_workflow(root: Path) -> dict[str, Any]:
    path = root / ".github" / "workflows" / "ci.yml"
    content = path.read_text(encoding="utf-8")
    required_phrases = (
        "push:",
        "pull_request:",
        "workflow_dispatch:",
        "ubuntu-latest",
        'version: "0.12.2"',
        "uv sync --locked --all-groups",
        "ruff check .",
        "pytest",
        "orchestration.pipeline",
        "evaluate_rag.py",
        "run_ai_evaluation.py --mode offline",
        "docker compose build",
        "container_smoke_test.py",
        "actions/upload-artifact@v4",
        "docker compose down --volumes",
    )
    missing = [phrase for phrase in required_phrases if phrase not in content]
    if missing:
        raise ValueError(f"CI workflow is missing required gates: {missing}.")
    return {
        "passed": True,
        "workflow": path.relative_to(root).as_posix(),
        "required_ci_gates_present": len(required_phrases),
        "github_actions_execution": "not verified locally",
    }


def _quality_gate_evidence(root: Path) -> dict[str, Any]:
    output_dir = root / "evidence" / "19_final_validation"
    junit_path = output_dir / "pytest-junit.xml"
    ruff_path = output_dir / "ruff-output.txt"
    junit = _junit_counts(junit_path)
    tests = junit["tests"]
    failures = junit["failures"]
    errors = junit["errors"]
    skipped = junit["skipped"]
    ruff_output = _read_text_output(ruff_path).strip()
    if tests <= 0 or failures or errors:
        raise ValueError(f"Pytest result XML reports {tests} tests, {failures} failures, {errors} errors.")
    if "All checks passed!" not in ruff_output:
        raise ValueError("Saved Ruff output does not record a clean run.")
    return {
        "passed": True,
        "pytest": {
            "tests": tests,
            "passed": tests - failures - errors - skipped,
            "failures": failures,
            "errors": errors,
            "skipped": skipped,
            "junit_path": junit_path.relative_to(root).as_posix(),
        },
        "ruff": {
            "status": "passed",
            "output_path": ruff_path.relative_to(root).as_posix(),
        },
        "pytest_exit_code": 0,
        "ruff_exit_code": 0,
    }


def _result_status(action: Any) -> tuple[str, dict[str, Any], str | None]:
    try:
        details = action()
        passed = details.pop("passed", True)
        return ("PASS" if passed else "FAIL"), details, None
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        sqlite3.Error,
        duckdb.Error,
        subprocess.SubprocessError,
        ET.ParseError,
    ) as error:
        return "FAIL", {}, f"{type(error).__name__}: {error}"


def _append_check(
    checks: list[dict[str, Any]],
    root: Path,
    name: str,
    action: Any,
    *,
    required: bool,
    evidence_paths: list[str],
) -> None:
    status, details, error = _result_status(action)
    _check(
        checks,
        name=name,
        status=status,
        required=required,
        details=details,
        evidence_paths=[path for path in evidence_paths if (root / path).exists()],
        notes=error,
    )


def _inventory_status(path: Path) -> tuple[str, str | None]:
    if path.suffix.casefold() == ".xml":
        try:
            counts = _junit_counts(path)
        except (OSError, ValueError, ET.ParseError):
            return "NOT_VERIFIED", "JUnit XML could not be parsed."
        return (
            ("PASS", None)
            if counts["tests"] > 0 and counts["failures"] == 0 and counts["errors"] == 0
            else ("FAIL", "JUnit XML contains failures or no test cases.")
        )
    if path.name == "ruff-output.txt":
        text = _read_text_output(path)
        return (
            ("PASS", None)
            if "All checks passed!" in text
            else ("FAIL", "Saved Ruff output does not show a clean run.")
        )
    if path.suffix.casefold() == ".json":
        try:
            report = _read_json(path)
        except (OSError, ValueError, json.JSONDecodeError):
            return "NOT_VERIFIED", "JSON could not be parsed."
        if report.get("acceptance_passed") is False:
            return "FAIL", "Stored evaluation did not meet its acceptance gates."
        if report.get("acceptance_passed") is True:
            return "PASS", None
        if report.get("evaluation_status") == "completed":
            metrics = report.get("metrics") or {}
            if (
                metrics.get("probe_count", 0) > 0
                and metrics.get("passed_probe_count") == metrics.get("probe_count")
            ):
                return "PASS", None
            if (
                "hit_rate_at_3" in metrics
                and metrics.get("hit_rate_at_3", 0)
                >= metrics.get("acceptance_threshold_hit_rate_at_3", 1)
            ):
                return "PASS", None
        metrics = report.get("metrics") or {}
        if (
            "hit_rate_at_3" in metrics
            and metrics.get("hit_rate_at_3", 0)
            >= metrics.get("acceptance_threshold_hit_rate_at_3", 1)
            and metrics.get("citation_validity_rate") == 1.0
        ):
            return "PASS", None
        if report.get("evaluation_status") == "completed_with_errors":
            return "BLOCKED", "Provider evaluation completed with API errors."
        if report.get("overall_pipeline_status") == "completed":
            return "PASS", None
        if report.get("pipeline_status") == "completed":
            return "PASS", None
        if report.get("verification_status") == "passed":
            return "PASS", None
        if report.get("pipeline_status") == "passed":
            return "PASS", None
        if report.get("status") in {"completed", "passed", "healthy"}:
            return "PASS", None
        record_counts = report.get("record_counts")
        if record_counts == SOURCE_COUNTS:
            return "PASS", None
        report_results = report.get("results")
        if (
            report.get("synthetic_business_data") is True
            and report.get("traffic_type") == "offline"
            and isinstance(report_results, list)
            and report_results
            and all(isinstance(row, dict) and row.get("trace_id") for row in report_results)
        ):
            return "PASS", None
        return "NOT_VERIFIED", "Artifact exists; contents do not establish a pass status."
    if path.name == "pytest_results.txt":
        text = _read_text_output(path)
        if "passed" in text.casefold() and "failed" not in text.casefold():
            return "PASS", None
    return "NOT_VERIFIED", "Artifact exists; no machine-readable pass status was identified."


def _write_evidence_inventory(root: Path) -> tuple[Path, Path, int, list[str]]:
    evidence_root = root / "evidence"
    rows: list[dict[str, str]] = []
    empty_directories: list[str] = []
    for directory in sorted(path for path in evidence_root.iterdir() if path.is_dir()):
        activity, requirement = ACTIVITY_REQUIREMENTS.get(
            directory.name, ("19", "Final validation and supporting evidence")
        )
        files = sorted(path for path in directory.rglob("*") if path.is_file())
        if not files:
            rel = directory.relative_to(root).as_posix()
            empty_directories.append(rel)
            rows.append(
                {
                    "evidence_id": f"E{len(rows) + 1:04d}",
                    "activity": activity,
                    "requirement": requirement,
                    "relative_file_path": rel + "/",
                    "description": "Evidence directory is empty.",
                    "verification_status": "NOT_VERIFIED",
                    "missing_evidence_notes": "No durable artifact or screenshot is present.",
                }
            )
        for path in files:
            status, note = _inventory_status(path)
            rows.append(
                {
                    "evidence_id": f"E{len(rows) + 1:04d}",
                    "activity": activity,
                    "requirement": requirement,
                    "relative_file_path": path.relative_to(root).as_posix(),
                    "description": path.stem.replace("_", " ").replace("-", " ").strip().capitalize(),
                    "verification_status": status,
                    "missing_evidence_notes": note or "",
                }
            )

    supporting_references = [
        ("01", "Python setup and lock", ".python-version"),
        ("02", "Synthetic generator", "scripts/generate_data.py"),
        ("02", "Synthetic data dictionary", "docs/DATA_DICTIONARY.md"),
        ("03", "Ingestion implementation", "ingestion/pipeline.py"),
        ("04", "dbt models and tests", "dbt_retail/models"),
        ("05", "Local orchestration", "orchestration/pipeline.py"),
        ("06", "Fabric notebook sources", "fabric/notebooks"),
        ("07", "Operational runbook", "docs/RUNBOOK.md"),
        ("11", "NLQA implementation", "ai_assistant/nlqa"),
        ("12", "RAG implementation", "ai_assistant/rag"),
        ("13", "AI evaluation and guardrails", "ai_assistant/ai_evaluation"),
        ("14", "Monitoring implementation", "monitoring"),
        ("15", "Docker deployment", "Dockerfile"),
        ("16", "CI workflow", ".github/workflows/ci.yml"),
        ("18", "Historical error-resolution log", "docs/ERROR_RESOLUTION_LOG.md"),
        ("19", "Project architecture", "docs/ARCHITECTURE.md"),
        ("19", "AI usage disclosure", "docs/AI_USAGE_LOG.md"),
        ("19", "Test results", "docs/testing_and_results.md"),
        ("19", "Model card", "docs/model_card.md"),
        ("19", "Prompt card", "docs/prompt_card.md"),
        ("19", "AI risk assessment", "docs/ai_risk_assessment.md"),
        ("19", "Deployment documentation", "docs/deployment.md"),
        ("19", "Data lineage documentation", "docs/data_lineage.md"),
        ("19", "Security and governance documentation", "docs/security_and_governance.md"),
        ("19", "Known limitations", "docs/limitations.md"),
        ("19", "Troubleshooting guide", "docs/troubleshooting.md"),
        ("19", "Final validation report", "evidence/19_final_validation/final_validation.json"),
        ("20", "Submission preparation draft", "docs/CAPSTONE_SUBMISSION_DRAFT.md"),
        ("20", "Technical preparation draft", "docs/TECHNICAL_PREPARATION_DRAFT.md"),
        ("21", "Repository ignore rules", ".gitignore"),
    ]
    for activity, requirement, ref in supporting_references:
        target = root / ref
        if not target.exists():
            continue
        rows.append(
            {
                "evidence_id": f"E{len(rows) + 1:04d}",
                "activity": activity,
                "requirement": requirement,
                "relative_file_path": target.relative_to(root).as_posix(),
                "description": "Implementation or documentation reference; not runtime evidence.",
                "verification_status": "NOT_VERIFIED",
                "missing_evidence_notes": "Source file presence alone does not prove execution or reviewer acceptance.",
            }
        )

    manifest_path = evidence_root / "evidence_manifest.csv"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(
            target,
            fieldnames=(
                "evidence_id",
                "activity",
                "requirement",
                "relative_file_path",
                "description",
                "verification_status",
                "missing_evidence_notes",
            ),
        )
        writer.writeheader()
        writer.writerows(rows)

    index_path = evidence_root / "EVIDENCE_INDEX.md"
    counts = Counter(row["verification_status"] for row in rows)
    lines = [
        "# RetailIQ Evidence Index",
        "",
        f"Generated from the current repository evidence tree on {datetime.now(UTC).isoformat()}.",
        "The index inventories existing artifacts; source files and local manifests do not prove cloud execution or reviewer approval.",
        "",
        "- Manifest: [evidence_manifest.csv](evidence_manifest.csv)",
        f"- Inventory rows: {len(rows)}",
        "- Status counts: " + ", ".join(f"{key} {counts[key]}" for key in sorted(counts)),
        "",
        "## Empty evidence folders",
        "",
    ]
    if empty_directories:
        lines.extend(f"- `{path}` — no persisted evidence files." for path in empty_directories)
    else:
        lines.append("- None.")
    lines.extend(
        [
            "",
            "## Manual evidence checklist",
            "",
            "- [ ] Fabric OneLake location and successful Bronze/Silver/Gold pipeline run, including Delta table counts and quarantine checks.",
            "- [ ] Fabric semantic model `SM_RetailIQ`: model diagram, five-table star schema, six relationships, and fifteen measures.",
            "- [ ] Power BI report: actual saved report name, page screenshots, visuals, filters, and exported report file.",
            "- [ ] RLS: role definitions plus a real identity-level test showing allowed and denied regional rows. Regional filter logic alone is not RLS proof; the known SSO limitation remains.",
            "- [ ] Fabric lineage and endorsement screenshots or exports.",
            "- [ ] Performance benchmark setup, actual measurements, and comparison methodology.",
            "- [ ] GitHub Actions successful run and uploaded artifacts after a remote is configured.",
            "- [ ] Docker image/build, health, and post-restart persistence evidence file or screenshots; previous execution output was reused for this validation.",
            "- [ ] Any instructor-provided rubric, reviewer feedback, or sign-off; none is inferred by this repository.",
            "",
            "See `docs/CAPSTONE_SUBMISSION_DRAFT.md` for the submission checklist and `docs/TECHNICAL_PREPARATION_DRAFT.md` for viva preparation.",
            "",
        ]
    )
    index_path.write_text("\n".join(lines), encoding="utf-8")
    return index_path, manifest_path, len(rows), empty_directories


def _write_markdown(path: Path, report: dict[str, Any]) -> None:
    lines = [
        "# Final Validation Report",
        "",
        f"- Validation ID: `{report['validation_id']}`",
        f"- Generated (UTC): `{report['generated_at_utc']}`",
        f"- Overall readiness: **{report['overall_readiness']}**",
        f"- Duration: `{report['execution_duration_seconds']:.3f}s`",
        "",
        "## Results",
        "",
        "| Check | Status | Required local gate | Notes |",
        "| --- | --- | --- | --- |",
    ]
    for check in report["checks"]:
        notes = check.get("notes") or ""
        if not notes:
            notes = check["details"].get("notes", "")
        lines.append(
            f"| {check['name']} | **{check['status']}** | "
            f"{'yes' if check['required_local_check'] else 'no'} | {notes} |"
        )
    lines.extend(
        [
            "",
            "## Actual offline evaluation metrics",
            "",
        ]
    )
    for check_name in ("Offline RAG evaluation", "Offline and mocked AI evaluation"):
        matching = next((item for item in report["checks"] if item["name"] == check_name), None)
        if matching and matching["details"]:
            metrics = matching["details"].get("metrics") or matching["details"].get("offline_metrics")
            if metrics:
                lines.append(f"### {check_name}")
                lines.append("")
                lines.append("```json")
                lines.append(json.dumps(metrics, indent=2, sort_keys=True))
                lines.extend(["```", ""])
    lines.extend(
        [
            "## Interpretation",
            "",
            "A `PASS` for a local package or source-code check does not establish Fabric cloud execution, Power BI publication, effective user-level RLS, reviewer approval, or a successful GitHub-hosted run. `BLOCKED` and `NOT_VERIFIED` items are retained explicitly. Live Gemini was not called.",
            "",
            "## Evidence",
            "",
        ]
    )
    for check in report["checks"]:
        for evidence_path in check["evidence_paths"]:
            lines.append(f"- `{evidence_path}`")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_final_validation(root: Path = ROOT) -> dict[str, Any]:
    root = root.resolve()
    output_dir = root / "evidence" / "19_final_validation"
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    required_checks = [
        (
            "Synthetic source counts, schemas, keys, and business rules",
            lambda: _source_integrity(root),
            ["data/raw/sales.csv", "data/raw/retail_operations.db"],
        ),
        (
            "Validated Silver Parquet schemas and types",
            lambda: _silver_integrity(root),
            [f"data/processed/{table}.parquet" for table in SOURCE_COUNTS],
        ),
        (
            "Gold manifest, schemas, row counts, and totals",
            lambda: _gold_integrity(root),
            ["data/gold/manifest.json"],
        ),
        (
            "DuckDB reconciliation and reporting-date semantics",
            lambda: _warehouse_and_dates(root),
            ["data/warehouse/retailiq.duckdb", "evidence/05_dbt_modelling/warehouse_reconciliation.json"],
        ),
        (
            "Ingestion and latest orchestration run",
            lambda: _ingestion_and_orchestration(root),
            ["evidence/03_data_ingestion/ingestion_summary.json"],
        ),
        (
            "dbt build results and two-run idempotency",
            lambda: _dbt_and_idempotency(root),
            ["dbt_retail/target/run_results.json", "evidence/07_orchestration/idempotency_verification.json"],
        ),
        (
            "NLQA approved templates and read-only execution controls",
            lambda: _nlqa_controls(root),
            ["ai_assistant/nlqa/query_catalog.py", "data/warehouse/retailiq.duckdb"],
        ),
        (
            "Offline RAG evaluation",
            lambda: _rag_metrics(root),
            ["evidence/12_rag_pipeline/retrieval_evaluation.json"],
        ),
        (
            "Offline and mocked AI evaluation",
            lambda: _ai_metrics(root),
            ["evidence/13_ai_evaluation/ai_evaluation_offline.json", "evidence/13_ai_evaluation/ai_evaluation_mocked.json"],
        ),
        (
            "GitHub Actions workflow configuration",
            lambda: _check_ci_workflow(root),
            [".github/workflows/ci.yml"],
        ),
        (
            "Pytest and Ruff execution results",
            lambda: _quality_gate_evidence(root),
            [
                "evidence/19_final_validation/pytest-junit.xml",
                "evidence/19_final_validation/ruff-output.txt",
            ],
        ),
        (
            "Tracked sensitive paths and generated caches",
            lambda: _git_readiness(root),
            [".gitignore"],
        ),
    ]
    for name, action, paths in required_checks:
        _append_check(
            checks,
            root,
            name,
            action,
            required=True,
            evidence_paths=paths,
        )

    _append_check(
        checks,
        root,
        "Fabric local package and notebook sources",
        lambda: _fabric_local_package(root),
        required=False,
        evidence_paths=[
            "fabric/notebooks/01_bronze_ingestion.py",
            "evidence/06_fabric_medallion/fabric_upload_manifest.json",
        ],
    )
    _append_check(
        checks,
        root,
        "Actual offline monitoring traffic",
        lambda: _monitoring_evidence(root),
        required=False,
        evidence_paths=["evidence/14_observability"],
    )
    _append_check(
        checks,
        root,
        "Previously executed Docker smoke and persistence checks",
        lambda: _docker_evidence(root),
        required=False,
        evidence_paths=[
            "evidence/14_docker_deployment/container_validation_reused.json",
            "evidence/19_final_validation/docker-health.json",
            "evidence/19_final_validation/docker-smoke-before-restart.json",
            "evidence/19_final_validation/docker-smoke-after-restart.json",
        ],
    )

    _check(
        checks,
        name="Fabric cloud pipeline and Delta table execution",
        status="NOT_VERIFIED",
        required=False,
        details={},
        evidence_paths=["fabric/notebooks"],
        notes="Notebook sources and local upload package exist; no Fabric cloud execution evidence is present.",
    )
    _check(
        checks,
        name="Power BI saved report and visuals",
        status="NOT_VERIFIED",
        required=False,
        details={"planned_report_name": "RPT_RetailIQ_Executive_Analytics"},
        evidence_paths=[],
        notes="The actual saved report name and visuals require manual verification; no PBIX/PBIT is present.",
    )
    _check(
        checks,
        name="Effective regional user-level RLS",
        status="BLOCKED",
        required=False,
        details={},
        evidence_paths=["docs/ai_risk_assessment.md"],
        notes="Regional filtering logic was tested, but SSO blocked native user-level enforcement verification.",
    )
    _check(
        checks,
        name="Performance benchmarking evidence",
        status="NOT_VERIFIED",
        required=False,
        details={},
        evidence_paths=[],
        notes="No persisted Activity 17 benchmark results were found.",
    )
    _check(
        checks,
        name="Live Gemini baseline/enhanced evaluation",
        status="BLOCKED",
        required=False,
        details={
            "baseline": "completed_with_errors",
            "enhanced": "completed_with_errors",
            "answers_recorded": 0,
            "questions_per_variant": 15,
        },
        evidence_paths=[
            "evidence/11_nlqa/evaluation_baseline.json",
            "evidence/11_nlqa/evaluation_enhanced.json",
        ],
        notes="Existing reports have 0 answered cases in both variants; prior provider 504/429 errors remain preserved. No new Gemini request was made.",
    )
    _check(
        checks,
        name="Verified API cost",
        status="NOT_APPLICABLE",
        required=False,
        details={"estimated_cost": None, "currency": "USD"},
        evidence_paths=["docs/RUNBOOK.md"],
        notes="No live token usage and verified token pricing configuration are available; cost is unavailable, not zero.",
    )
    _check(
        checks,
        name="GitHub Actions hosted execution",
        status="NOT_VERIFIED",
        required=False,
        details={},
        evidence_paths=[".github/workflows/ci.yml"],
        notes="Workflow is configured locally, but no Git remote is configured and no remote Actions run was attempted.",
    )

    required_failures = [
        item["name"]
        for item in checks
        if item["required_local_check"] and item["status"] == "FAIL"
    ]
    if required_failures:
        overall = "FAIL"
    elif any(item["status"] in {"BLOCKED", "NOT_VERIFIED"} for item in checks):
        overall = "BLOCKED"
    else:
        overall = "PASS"
    report: dict[str, Any] = {
        "validation_id": str(uuid4()),
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "overall_readiness": overall,
        "required_local_failures": required_failures,
        "checks": checks,
        "execution_duration_seconds": round(time.perf_counter() - started, 6),
        "expected_financial_totals": FINANCIAL_TOTALS,
        "expected_source_records": sum(SOURCE_COUNTS.values()),
        "expected_gold_records": sum(GOLD_COUNTS.values()),
    }
    json_path = output_dir / "final_validation.json"
    markdown_path = output_dir / "final_validation.md"
    json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    _write_markdown(markdown_path, report)
    index_path, manifest_path, inventory_count, empty_directories = _write_evidence_inventory(root)
    report["evidence_inventory"] = {
        "index_path": index_path.relative_to(root).as_posix(),
        "manifest_path": manifest_path.relative_to(root).as_posix(),
        "row_count": inventory_count,
        "empty_evidence_directories": empty_directories,
    }
    report["execution_duration_seconds"] = round(time.perf_counter() - started, 6)
    json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    _write_markdown(markdown_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        report = run_final_validation(args.root)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Final validation could not complete: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    summary = {
        "validation_id": report["validation_id"],
        "overall_readiness": report["overall_readiness"],
        "required_local_failures": report["required_local_failures"],
        "check_statuses": dict(Counter(check["status"] for check in report["checks"])),
        "report": "evidence/19_final_validation/final_validation.json",
        "markdown": "evidence/19_final_validation/final_validation.md",
        "evidence_index": "evidence/EVIDENCE_INDEX.md",
        "evidence_manifest": "evidence/evidence_manifest.csv",
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 1 if report["required_local_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
