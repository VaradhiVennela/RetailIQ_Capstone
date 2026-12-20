# Fabric PySpark notebook source. Run in a Fabric Lakehouse notebook.
# ruff: noqa: F821

import json

from pyspark.sql import functions as F
from pyspark.sql import types as T

MANIFEST_PATH = "Files/retailiq/manifest.json"
GOLD_FILE_ROOT = "Files/retailiq/gold"
MONEY = T.DecimalType(18, 2)
LAYER_TABLES = {
    "bronze": ("sales", "customers", "products", "returns"),
    "silver_reference": ("sales", "customers", "products", "returns"),
}
PRIMARY_KEYS = {
    "bronze_sales": "sale_id",
    "bronze_customers": "customer_id",
    "bronze_products": "product_id",
    "bronze_returns": "return_id",
    "silver_sales": "sale_id",
    "silver_customers": "customer_id",
    "silver_products": "product_id",
    "silver_returns": "return_id",
    "gold_dim_customer": "customer_key",
    "gold_dim_product": "product_key",
    "gold_dim_date": "date_key",
    "gold_fact_sales": "sale_id",
    "gold_fact_returns": "return_id",
}

manifest_text = "\n".join(
    row["value"] for row in spark.read.text(MANIFEST_PATH).collect()
)
integration_manifest = json.loads(manifest_text)
source_pipeline_run_id = integration_manifest["source_pipeline_run_id"]
expected_counts = integration_manifest["record_counts"]
expected_totals = integration_manifest["financial_reconciliation"][
    "expected_baseline"
]
checks = {}


def _table_count(table_name):
    return spark.table(table_name).count()


def _unique_non_null(table_name, column):
    frame = spark.table(table_name)
    duplicate_count = (
        frame.groupBy(column).count().filter(F.col("count") > 1).limit(1).count()
    )
    null_count = frame.filter(F.col(column).isNull()).limit(1).count()
    return duplicate_count == 0 and null_count == 0


def _no_orphans(child, child_column, parent, parent_column):
    child_frame = spark.table(child).alias("child")
    parent_frame = spark.table(parent).select(
        F.col(parent_column).alias("_parent_key")
    )
    return (
        child_frame.join(
            parent_frame,
            F.col(f"child.{child_column}") == F.col("_parent_key"),
            "left_anti",
        )
        .limit(1)
        .count()
        == 0
    )


def _table_totals(sales_table, sales_amount, returns_table, return_amount):
    gross = spark.table(sales_table).agg(
        F.sum(F.col(sales_amount).cast(MONEY)).alias("total")
    ).first()["total"]
    refunds = spark.table(returns_table).agg(
        F.sum(F.col(return_amount).cast(MONEY)).alias("total")
    ).first()["total"]
    return {
        "gross_revenue": f"{gross:.2f}",
        "refunds": f"{refunds:.2f}",
        "net_revenue": f"{gross - refunds:.2f}",
    }


for table_name, expected_count in expected_counts["bronze"].items():
    actual_count = _table_count(f"bronze_{table_name}")
    checks[f"bronze_{table_name}_count"] = actual_count == expected_count
for table_name, expected_count in expected_counts["silver_reference"].items():
    actual_count = _table_count(f"silver_{table_name}")
    checks[f"silver_{table_name}_count"] = actual_count == expected_count
for dataset_name, expected_count in expected_counts["gold"].items():
    table_name = f"gold_{dataset_name}"
    actual_count = _table_count(table_name)
    checks[f"{table_name}_count"] = actual_count == expected_count
    exported = spark.read.parquet(f"{GOLD_FILE_ROOT}/{dataset_name}.parquet")
    published = spark.table(table_name)
    checks[f"{table_name}_matches_dbt_export"] = not (
        published.exceptAll(exported).limit(1).count()
        or exported.exceptAll(published).limit(1).count()
    )

for table_name, key_column in PRIMARY_KEYS.items():
    checks[f"{table_name}_{key_column}_unique_not_null"] = _unique_non_null(
        table_name, key_column
    )

for child, child_column, parent, parent_column, label in (
    ("bronze_sales", "customer_id", "bronze_customers", "customer_id", "bronze_sales_customer"),
    ("bronze_sales", "product_id", "bronze_products", "product_id", "bronze_sales_product"),
    ("bronze_returns", "sale_id", "bronze_sales", "sale_id", "bronze_returns_sale"),
    ("silver_sales", "customer_id", "silver_customers", "customer_id", "silver_sales_customer"),
    ("silver_sales", "product_id", "silver_products", "product_id", "silver_sales_product"),
    ("silver_returns", "sale_id", "silver_sales", "sale_id", "silver_returns_sale"),
    ("gold_fact_sales", "customer_key", "gold_dim_customer", "customer_key", "gold_sales_customer"),
    ("gold_fact_sales", "product_key", "gold_dim_product", "product_key", "gold_sales_product"),
    ("gold_fact_sales", "date_key", "gold_dim_date", "date_key", "gold_sales_date"),
    ("gold_fact_returns", "sale_id", "gold_fact_sales", "sale_id", "gold_returns_sale"),
    ("gold_fact_returns", "customer_key", "gold_dim_customer", "customer_key", "gold_returns_customer"),
    ("gold_fact_returns", "product_key", "gold_dim_product", "product_key", "gold_returns_product"),
    ("gold_fact_returns", "return_date_key", "gold_dim_date", "date_key", "gold_returns_event_date"),
    ("gold_fact_returns", "original_sale_date_key", "gold_dim_date", "date_key", "gold_returns_original_date"),
):
    checks[f"{label}_fk"] = _no_orphans(
        child, child_column, parent, parent_column
    )

bronze_totals = _table_totals(
    "bronze_sales", "gross_amount", "bronze_returns", "refund_amount"
)
silver_totals = _table_totals(
    "silver_sales", "gross_amount", "silver_returns", "refund_amount"
)
gold_totals = _table_totals(
    "gold_fact_sales", "gross_revenue", "gold_fact_returns", "refund_amount"
)
checks["bronze_financials_match_baseline"] = bronze_totals == expected_totals
checks["silver_financials_match_baseline"] = silver_totals == expected_totals
checks["gold_financials_match_baseline"] = gold_totals == expected_totals
checks["bronze_silver_gold_financials_match"] = (
    bronze_totals == silver_totals == gold_totals
)

if not all(checks.values()):
    raise ValueError(f"Medallion validation failed: {checks}")

print(
    json.dumps(
        {
            "status": "passed",
            "source_pipeline_run_id": source_pipeline_run_id,
            "record_counts": {
                "bronze": {
                    name: _table_count(f"bronze_{name}")
                    for name in LAYER_TABLES["bronze"]
                },
                "silver": {
                    name: _table_count(f"silver_{name}")
                    for name in LAYER_TABLES["silver_reference"]
                },
                "gold": {
                    name: _table_count(f"gold_{name}")
                    for name in expected_counts["gold"]
                },
            },
            "financial_totals": {
                "bronze": bronze_totals,
                "silver": silver_totals,
                "gold": gold_totals,
            },
            "checks": checks,
        },
        indent=2,
        sort_keys=True,
    )
)
