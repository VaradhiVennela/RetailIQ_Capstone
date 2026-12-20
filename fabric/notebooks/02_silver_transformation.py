# Fabric PySpark notebook source. Run in a Fabric Lakehouse notebook.
# ruff: noqa: F821

import json
from functools import reduce

from pyspark.sql import functions as F
from pyspark.sql import types as T

spark.conf.set("spark.sql.session.timeZone", "UTC")

MANIFEST_PATH = "Files/retailiq/manifest.json"
SILVER_REFERENCE_ROOT = "Files/retailiq/silver_reference"
MONEY = T.DecimalType(18, 2)

manifest_text = "\n".join(
    row["value"] for row in spark.read.text(MANIFEST_PATH).collect()
)
integration_manifest = json.loads(manifest_text)
source_pipeline_run_id = integration_manifest["source_pipeline_run_id"]
expected_counts = integration_manifest["record_counts"]["silver_reference"]
expected_totals = integration_manifest["financial_reconciliation"][
    "expected_baseline"
]

business_columns = {
    "customers": ("customer_id", "customer_segment", "city", "region", "join_date"),
    "products": ("product_id", "product_name", "category", "unit_price", "unit_cost"),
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
    "returns": (
        "return_id",
        "sale_id",
        "return_date",
        "return_quantity",
        "refund_amount",
        "return_reason",
    ),
}
string_columns = {
    "customers": ("customer_id", "customer_segment", "city", "region"),
    "products": ("product_id", "product_name", "category"),
    "sales": ("sale_id", "customer_id", "product_id", "payment_method"),
    "returns": ("return_id", "sale_id", "return_reason"),
}
primary_keys = {
    "customers": "customer_id",
    "products": "product_id",
    "sales": "sale_id",
    "returns": "return_id",
}


def _read_bronze(table_name):
    return spark.table(f"bronze_{table_name}").select(
        *business_columns[table_name]
    )


def _with_rules(frame, table_name, rules):
    key = primary_keys[table_name]
    duplicate_keys = (
        frame.groupBy(key)
        .count()
        .filter(F.col(key).isNotNull() & (F.col("count") > 1))
        .select(F.col(key).alias("_duplicate_key"))
    )
    joined = frame.join(
        duplicate_keys,
        frame[key] == duplicate_keys["_duplicate_key"],
        "left",
    )
    all_rules = list(rules)
    all_rules.append(
        (F.col("_duplicate_key").isNotNull(), "duplicate_primary_key")
    )
    rule_values = [
        F.when(condition, F.lit(rule_name))
        for condition, rule_name in all_rules
    ]
    return joined.withColumn(
        "_failed_rules", F.concat_ws("|", *rule_values)
    ).drop("_duplicate_key")


def _required_rules(table_name):
    required = []
    for column in business_columns[table_name]:
        value = F.col(column)
        condition = value.isNull()
        if column in string_columns[table_name]:
            condition = condition | (F.length(F.trim(value)) == 0)
        required.append((condition, f"required:{column}"))
    return required


def _reference_normalized(frame, table_name):
    output = []
    for column in business_columns[table_name]:
        value = F.col(column)
        if column in ("sale_date", "join_date", "return_date"):
            value = value.cast(T.DateType())
        elif column in ("quantity", "return_quantity"):
            value = value.cast(T.LongType())
        elif column in (
            "unit_price",
            "unit_cost",
            "gross_amount",
            "refund_amount",
        ):
            value = value.cast(MONEY)
        else:
            value = value.cast(T.StringType())
        output.append(value.alias(column))
    return frame.select(*output)


def _records_differ(left, right):
    return (
        left.exceptAll(right).limit(1).count() != 0
        or right.exceptAll(left).limit(1).count() != 0
    )


def _quarantine_rows(frame, table_name):
    key = primary_keys[table_name]
    record_json = F.to_json(
        F.struct(*[F.col(column) for column in business_columns[table_name]])
    )
    return frame.filter(F.length(F.col("_failed_rules")) > 0).select(
        F.lit(table_name).alias("source_table"),
        F.col(key).cast("string").alias("record_identifier"),
        F.col("_failed_rules").alias("failed_validation_rules"),
        F.lit(source_pipeline_run_id).alias("source_pipeline_run_id"),
        F.current_timestamp().alias("rejected_at_utc"),
        record_json.alias("source_record_json"),
    )


customers = _read_bronze("customers")
customer_rules = _required_rules("customers")
customers_checked = _with_rules(customers, "customers", customer_rules)
accepted_customers = customers_checked.filter(F.col("_failed_rules") == "")

products = _read_bronze("products")
product_rules = _required_rules("products") + [
    (F.col("unit_price") <= F.lit(0).cast(MONEY), "non_positive_unit_price"),
    (F.col("unit_cost") <= F.lit(0).cast(MONEY), "non_positive_unit_cost"),
    (F.col("unit_cost") >= F.col("unit_price"), "product_cost_not_below_price"),
]
products_checked = _with_rules(products, "products", product_rules)
accepted_products = products_checked.filter(F.col("_failed_rules") == "")

sales = _read_bronze("sales")
customer_lookup = accepted_customers.select(
    F.col("customer_id").alias("_customer_id"),
    F.col("join_date").alias("_customer_join_date"),
)
product_lookup = accepted_products.select(
    F.col("product_id").alias("_product_id")
)
sales_with_parents = (
    sales.join(
        customer_lookup,
        sales["customer_id"] == customer_lookup["_customer_id"],
        "left",
    )
    .join(
        product_lookup,
        sales["product_id"] == product_lookup["_product_id"],
        "left",
    )
)
sales_rules = _required_rules("sales") + [
    (F.col("_customer_id").isNull(), "invalid_foreign_key:customer_id"),
    (F.col("_product_id").isNull(), "invalid_foreign_key:product_id"),
    (F.col("quantity") <= 0, "non_positive_quantity"),
    (F.col("unit_price") <= F.lit(0).cast(MONEY), "non_positive_unit_price"),
    (
        (F.col("sale_date") < F.lit("2025-01-01").cast("date"))
        | (F.col("sale_date") > F.lit("2025-12-31").cast("date")),
        "sale_date_outside_2025",
    ),
    (
        F.col("_customer_join_date") > F.col("sale_date"),
        "customer_join_date_after_sale",
    ),
    (
        F.col("gross_amount")
        != F.round(
            F.col("unit_price") * F.col("quantity"), 2
        ).cast(MONEY),
        "incorrect_gross_amount",
    ),
]
sales_checked = _with_rules(sales_with_parents, "sales", sales_rules).drop(
    "_customer_id", "_customer_join_date", "_product_id"
)
accepted_sales = sales_checked.filter(F.col("_failed_rules") == "")

returns = _read_bronze("returns")
sale_lookup = accepted_sales.select(
    F.col("sale_id").alias("_lookup_sale_id"),
    F.col("sale_date").alias("_sale_date"),
    F.col("quantity").alias("_purchased_quantity"),
    F.col("unit_price").alias("_sale_unit_price"),
)
returns_with_sales = returns.join(
    sale_lookup,
    returns["sale_id"] == sale_lookup["_lookup_sale_id"],
    "left",
).drop("_lookup_sale_id")
return_rules = _required_rules("returns") + [
    (F.col("_sale_date").isNull(), "invalid_foreign_key:sale_id"),
    (F.col("return_quantity") <= 0, "non_positive_return_quantity"),
    (F.col("return_date") < F.col("_sale_date"), "return_date_before_sale"),
    (
        F.col("return_quantity") > F.col("_purchased_quantity"),
        "return_quantity_exceeds_purchased",
    ),
    (
        F.col("refund_amount")
        != F.round(
            F.col("_sale_unit_price") * F.col("return_quantity"), 2
        ).cast(MONEY),
        "incorrect_refund_amount",
    ),
]
returns_checked = _with_rules(
    returns_with_sales, "returns", return_rules
).drop("_sale_date", "_purchased_quantity", "_sale_unit_price")
valid_return_candidates = returns_checked.filter(F.col("_failed_rules") == "")
sale_quantities = accepted_sales.select(
    F.col("sale_id").alias("_quantity_sale_id"),
    F.col("quantity").alias("_quantity_purchased"),
)
over_returned_sales = (
    valid_return_candidates.groupBy("sale_id")
    .agg(F.sum("return_quantity").alias("_total_returned"))
    .join(
        sale_quantities,
        F.col("sale_id") == F.col("_quantity_sale_id"),
        "inner",
    )
    .filter(F.col("_total_returned") > F.col("_quantity_purchased"))
    .select(F.col("sale_id").alias("_over_returned_sale_id"))
)
returns_checked = (
    returns_checked.join(
        over_returned_sales,
        returns_checked["sale_id"]
        == over_returned_sales["_over_returned_sale_id"],
        "left",
    )
    .withColumn(
        "_failed_rules",
        F.when(
            F.col("_over_returned_sale_id").isNotNull()
            & (F.col("_failed_rules") == ""),
            F.lit("return_quantity_exceeds_purchased_total"),
        ).otherwise(F.col("_failed_rules")),
    )
    .drop("_over_returned_sale_id")
)
accepted_returns = returns_checked.filter(F.col("_failed_rules") == "")

checked_frames = {
    "customers": customers_checked,
    "products": products_checked,
    "sales": sales_checked,
    "returns": returns_checked,
}
quarantine_frames = [
    _quarantine_rows(frame, name) for name, frame in checked_frames.items()
]
quarantine = reduce(
    lambda left, right: left.unionByName(right), quarantine_frames
)
(
    quarantine.write.format("delta")
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable("silver_quarantine")
)

accepted_frames = {
    "customers": accepted_customers,
    "products": accepted_products,
    "sales": accepted_sales,
    "returns": accepted_returns,
}
checks = {}
for table_name, frame in accepted_frames.items():
    business_frame = frame.select(*business_columns[table_name])
    expected_count = expected_counts[table_name]
    actual_count = business_frame.count()
    checks[f"{table_name}_accepted_count"] = actual_count == expected_count
    reference = spark.read.parquet(
        f"{SILVER_REFERENCE_ROOT}/{table_name}.parquet"
    )
    normalized_actual = _reference_normalized(business_frame, table_name)
    normalized_reference = _reference_normalized(reference, table_name)
    checks[f"{table_name}_matches_local_reference"] = not _records_differ(
        normalized_actual, normalized_reference
    )
    accepted_frames[table_name] = business_frame

if not all(checks.values()):
    raise ValueError(f"Silver validation or local-reference comparison failed: {checks}")

gross_revenue = accepted_frames["sales"].agg(
    F.sum("gross_amount").cast(MONEY).alias("total")
).first()["total"]
total_refunds = accepted_frames["returns"].agg(
    F.sum("refund_amount").cast(MONEY).alias("total")
).first()["total"]
actual_totals = {
    "gross_revenue": f"{gross_revenue:.2f}",
    "refunds": f"{total_refunds:.2f}",
    "net_revenue": f"{gross_revenue - total_refunds:.2f}",
}
checks["silver_financial_totals_match_baseline"] = actual_totals == expected_totals
if not checks["silver_financial_totals_match_baseline"]:
    raise ValueError(f"Silver financial reconciliation failed: {actual_totals}")

for table_name, frame in accepted_frames.items():
    output = frame.withColumn(
        "source_pipeline_run_id", F.lit(source_pipeline_run_id)
    ).withColumn("transformed_at_utc", F.current_timestamp())
    (
        output.write.format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .saveAsTable(f"silver_{table_name}")
    )

print(
    json.dumps(
        {
            "status": "completed",
            "source_pipeline_run_id": source_pipeline_run_id,
            "accepted_counts": {
                name: frame.count() for name, frame in accepted_frames.items()
            },
            "quarantined_count": quarantine.count(),
            "financial_totals": actual_totals,
            "checks": checks,
        },
        indent=2,
        sort_keys=True,
    )
)
