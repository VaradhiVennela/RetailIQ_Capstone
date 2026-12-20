# Fabric PySpark notebook source. Run in a Fabric Lakehouse notebook.
# ruff: noqa: F821

import json

from pyspark.sql import functions as F
from pyspark.sql import types as T

MANIFEST_PATH = "Files/retailiq/manifest.json"
GOLD_FILE_ROOT = "Files/retailiq/gold"
MONEY = T.DecimalType(18, 2)
GOLD_DATASETS = (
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
PRIMARY_KEYS = {
    "dim_customer": "customer_key",
    "dim_product": "product_key",
    "dim_date": "date_key",
    "fact_sales": "sale_id",
    "fact_returns": "return_id",
}

manifest_text = "\n".join(
    row["value"] for row in spark.read.text(MANIFEST_PATH).collect()
)
integration_manifest = json.loads(manifest_text)
source_pipeline_run_id = integration_manifest["source_pipeline_run_id"]
expected_counts = integration_manifest["record_counts"]["gold"]
expected_totals = integration_manifest["financial_reconciliation"][
    "expected_baseline"
]

silver = {
    name: spark.table(f"silver_{name}")
    for name in ("customers", "products", "sales", "returns")
}
gold = {
    name: spark.read.parquet(f"{GOLD_FILE_ROOT}/{name}.parquet")
    for name in GOLD_DATASETS
}
checks = {}


def _records_differ(left, right):
    return (
        left.exceptAll(right).limit(1).count() != 0
        or right.exceptAll(left).limit(1).count() != 0
    )


for name, frame in gold.items():
    actual_count = frame.count()
    checks[f"{name}_record_count"] = actual_count == expected_counts[name]
    primary_key = PRIMARY_KEYS.get(name)
    if primary_key:
        checks[f"{name}_primary_key_unique"] = (
            frame.groupBy(primary_key).count().filter(F.col("count") > 1).limit(1).count()
            == 0
        )
        checks[f"{name}_primary_key_not_null"] = (
            frame.filter(F.col(primary_key).isNull()).limit(1).count() == 0
        )

checks["dim_customer_matches_silver"] = not _records_differ(
    gold["dim_customer"].select(
        "customer_id", "customer_segment", "city", "region", "join_date"
    ),
    silver["customers"].select(
        "customer_id", "customer_segment", "city", "region", "join_date"
    ),
)
checks["dim_product_matches_silver"] = not _records_differ(
    gold["dim_product"].select(
        "product_id", "product_name", "category", "unit_price", "unit_cost"
    ),
    silver["products"].select(
        "product_id", "product_name", "category", "unit_price", "unit_cost"
    ),
)

fact_sales = gold["fact_sales"]
silver_sales = silver["sales"].select(
    "sale_id",
    "customer_id",
    "product_id",
    "sale_date",
    "quantity",
    "unit_price",
    "gross_amount",
)
sales_match = fact_sales.alias("f").join(
    silver_sales.alias("s"),
    F.col("f.sale_id") == F.col("s.sale_id"),
    "full_outer",
)
sales_mismatch = sales_match.filter(
    F.col("f.sale_id").isNull()
    | F.col("s.sale_id").isNull()
    | (F.col("f.customer_key") != F.col("s.customer_id"))
    | (F.col("f.product_key") != F.col("s.product_id"))
    | (F.col("f.sale_date") != F.col("s.sale_date"))
    | (F.col("f.quantity") != F.col("s.quantity"))
    | (F.col("f.unit_price") != F.col("s.unit_price"))
    | (F.col("f.gross_revenue") != F.col("s.gross_amount"))
)
checks["fact_sales_reconciles_to_silver"] = sales_mismatch.limit(1).count() == 0

silver_products = silver["products"].select(
    F.col("product_id").alias("_product_id"),
    F.col("unit_cost").alias("_unit_cost"),
)
sales_with_cost = fact_sales.join(
    silver_products,
    fact_sales["product_key"] == silver_products["_product_id"],
    "left",
)
checks["fact_sales_cost_and_profit_valid"] = (
    sales_with_cost.filter(
        F.col("_unit_cost").isNull()
        | (
            F.col("sales_cost")
            != F.round(F.col("_unit_cost") * F.col("quantity"), 2).cast(MONEY)
        )
        | (
            F.col("gross_profit_before_returns")
            != F.col("gross_revenue") - F.col("sales_cost")
        )
    )
    .limit(1)
    .count()
    == 0
)

fact_returns = gold["fact_returns"]
silver_returns = silver["returns"].select(
    "return_id", "sale_id", "return_date", "return_quantity", "refund_amount", "return_reason"
)
return_match = fact_returns.alias("f").join(
    silver_returns.alias("r"),
    F.col("f.return_id") == F.col("r.return_id"),
    "full_outer",
)
return_mismatch = return_match.filter(
    F.col("f.return_id").isNull()
    | F.col("r.return_id").isNull()
    | (F.col("f.sale_id") != F.col("r.sale_id"))
    | (F.col("f.return_date") != F.col("r.return_date"))
    | (F.col("f.return_quantity") != F.col("r.return_quantity"))
    | (F.col("f.refund_amount") != F.col("r.refund_amount"))
    | (F.col("f.return_reason") != F.col("r.return_reason"))
)
checks["fact_returns_reconciles_to_silver"] = (
    return_mismatch.limit(1).count() == 0
)

sale_lookup = silver_sales.select(
    F.col("sale_id").alias("_sale_id"),
    F.col("customer_id").alias("_sale_customer_id"),
    F.col("product_id").alias("_sale_product_id"),
    F.col("sale_date").alias("_original_sale_date"),
    F.col("unit_price").alias("_original_unit_price"),
)
returns_with_sale = fact_returns.join(
    sale_lookup,
    fact_returns["sale_id"] == sale_lookup["_sale_id"],
    "left",
)
checks["fact_returns_inherits_sale_dimensions_and_refund"] = (
    returns_with_sale.filter(
        F.col("_sale_id").isNull()
        | (F.col("customer_key") != F.col("_sale_customer_id"))
        | (F.col("product_key") != F.col("_sale_product_id"))
        | (F.col("original_sale_date") != F.col("_original_sale_date"))
        | (
            F.col("original_sale_date_key")
            != F.date_format(F.col("_original_sale_date"), "yyyyMMdd").cast("int")
        )
        | (
            F.col("return_date_key")
            != F.date_format(F.col("return_date"), "yyyyMMdd").cast("int")
        )
        | (
            F.col("refund_amount")
            != F.round(
                F.col("_original_unit_price") * F.col("return_quantity"), 2
            ).cast(MONEY)
        )
    )
    .limit(1)
    .count()
    == 0
)

customer_keys = gold["dim_customer"].select(
    F.col("customer_key").alias("_customer_key")
)
product_keys = gold["dim_product"].select(F.col("product_key").alias("_product_key"))
date_keys = gold["dim_date"].select(F.col("date_key").alias("_date_key"))
for fact_name, fact_frame, date_columns in (
    ("fact_sales", fact_sales, ("date_key",)),
    (
        "fact_returns",
        fact_returns,
        ("return_date_key", "original_sale_date_key"),
    ),
):
    checks[f"{fact_name}_customer_fk"] = (
        fact_frame.join(
            customer_keys,
            fact_frame["customer_key"] == customer_keys["_customer_key"],
            "left_anti",
        )
        .limit(1)
        .count()
        == 0
    )
    checks[f"{fact_name}_product_fk"] = (
        fact_frame.join(
            product_keys,
            fact_frame["product_key"] == product_keys["_product_key"],
            "left_anti",
        )
        .limit(1)
        .count()
        == 0
    )
    for column in date_columns:
        checks[f"{fact_name}_{column}_fk"] = (
            fact_frame.join(
                date_keys,
                fact_frame[column] == date_keys["_date_key"],
                "left_anti",
            )
            .limit(1)
            .count()
            == 0
        )

gross_revenue = fact_sales.agg(
    F.sum("gross_revenue").cast(MONEY).alias("total")
).first()["total"]
total_refunds = fact_returns.agg(
    F.sum("refund_amount").cast(MONEY).alias("total")
).first()["total"]
actual_totals = {
    "gross_revenue": f"{gross_revenue:.2f}",
    "refunds": f"{total_refunds:.2f}",
    "net_revenue": f"{gross_revenue - total_refunds:.2f}",
}
checks["gold_facts_reconcile_to_baseline"] = actual_totals == expected_totals
checks["gold_facts_reconcile_to_silver"] = (
    actual_totals
    == {
        "gross_revenue": f"{silver['sales'].agg(F.sum('gross_amount')).first()[0]:.2f}",
        "refunds": f"{silver['returns'].agg(F.sum('refund_amount')).first()[0]:.2f}",
        "net_revenue": f"{silver['sales'].agg(F.sum('gross_amount')).first()[0] - silver['returns'].agg(F.sum('refund_amount')).first()[0]:.2f}",
    }
)

if not all(checks.values()):
    raise ValueError(f"Gold validation failed; no Gold tables were published: {checks}")

for dataset_name, frame in gold.items():
    (
        frame.write.format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .saveAsTable(f"gold_{dataset_name}")
    )

print(
    json.dumps(
        {
            "status": "published",
            "source_pipeline_run_id": source_pipeline_run_id,
            "record_counts": {
                name: frame.count() for name, frame in gold.items()
            },
            "financial_totals": actual_totals,
            "checks": checks,
        },
        indent=2,
        sort_keys=True,
    )
)
