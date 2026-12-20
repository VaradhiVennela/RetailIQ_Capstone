# Fabric PySpark notebook source. Run in a Fabric Lakehouse notebook.
# ruff: noqa: F821

import json

from pyspark.sql import functions as F
from pyspark.sql import types as T

spark.conf.set("spark.sql.session.timeZone", "UTC")

MANIFEST_PATH = "Files/retailiq/manifest.json"
BRONZE_ROOT = "Files/retailiq/bronze"

manifest_text = "\n".join(
    row["value"] for row in spark.read.text(MANIFEST_PATH).collect()
)
integration_manifest = json.loads(manifest_text)
source_pipeline_run_id = integration_manifest["source_pipeline_run_id"]
expected_counts = integration_manifest["record_counts"]["bronze"]

schemas = {
    "sales": T.StructType(
        [
            T.StructField("sale_id", T.StringType(), True),
            T.StructField("customer_id", T.StringType(), True),
            T.StructField("product_id", T.StringType(), True),
            T.StructField("sale_date", T.DateType(), True),
            T.StructField("quantity", T.LongType(), True),
            T.StructField("unit_price", T.DecimalType(18, 2), True),
            T.StructField("gross_amount", T.DecimalType(18, 2), True),
            T.StructField("payment_method", T.StringType(), True),
        ]
    ),
    "customers": T.StructType(
        [
            T.StructField("customer_id", T.StringType(), True),
            T.StructField("customer_segment", T.StringType(), True),
            T.StructField("city", T.StringType(), True),
            T.StructField("region", T.StringType(), True),
            T.StructField("join_date", T.DateType(), True),
        ]
    ),
    "products": T.StructType(
        [
            T.StructField("product_id", T.StringType(), True),
            T.StructField("product_name", T.StringType(), True),
            T.StructField("category", T.StringType(), True),
            T.StructField("unit_price", T.DecimalType(18, 2), True),
            T.StructField("unit_cost", T.DecimalType(18, 2), True),
        ]
    ),
    "returns": T.StructType(
        [
            T.StructField("return_id", T.StringType(), True),
            T.StructField("sale_id", T.StringType(), True),
            T.StructField("return_date", T.DateType(), True),
            T.StructField("return_quantity", T.LongType(), True),
            T.StructField("refund_amount", T.DecimalType(18, 2), True),
            T.StructField("return_reason", T.StringType(), True),
        ]
    ),
}

bronze_frames = {}
for table_name, schema in schemas.items():
    source_path = f"{BRONZE_ROOT}/{table_name}.csv"
    frame = (
        spark.read.schema(schema)
        .option("header", True)
        .option("mode", "PERMISSIVE")
        .option("dateFormat", "yyyy-MM-dd")
        .csv(source_path)
    )
    expected_count = expected_counts[table_name]
    actual_count = frame.count()
    if actual_count != expected_count:
        raise ValueError(
            f"{table_name} Bronze CSV has {actual_count} rows; "
            f"expected {expected_count}."
        )
    bronze_frames[table_name] = frame.withColumn(
        "source_file", F.lit(source_path)
    ).withColumn(
        "source_pipeline_run_id", F.lit(source_pipeline_run_id)
    ).withColumn(
        "ingested_at_utc", F.current_timestamp()
    )

for table_name, frame in bronze_frames.items():
    (
        frame.write.format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .saveAsTable(f"bronze_{table_name}")
    )

print(
    json.dumps(
        {
            "status": "completed",
            "source_pipeline_run_id": source_pipeline_run_id,
            "record_counts": {
                name: frame.count() for name, frame in bronze_frames.items()
            },
            "tables": [f"bronze_{name}" for name in bronze_frames],
        },
        indent=2,
        sort_keys=True,
    )
)
