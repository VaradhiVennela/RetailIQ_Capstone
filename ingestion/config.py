"""Shared ingestion schemas, paths, and baseline expectations."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TABLE_COLUMNS = {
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
    "customers": (
        "customer_id",
        "customer_segment",
        "city",
        "region",
        "join_date",
    ),
    "products": (
        "product_id",
        "product_name",
        "category",
        "unit_price",
        "unit_cost",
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

PRIMARY_KEYS = {
    "sales": "sale_id",
    "customers": "customer_id",
    "products": "product_id",
    "returns": "return_id",
}

TABLE_ORDER = ("customers", "products", "sales", "returns")
REPORT_TABLE_ORDER = ("sales", "customers", "products", "returns")

BASELINE_COUNTS = {
    "sales": 5_000,
    "customers": 250,
    "products": 100,
    "returns": 500,
}

BASELINE_TOTALS = {
    "gross_revenue": "6756895.91",
    "refunds": "424108.86",
    "net_revenue": "6332787.05",
}


@dataclass(frozen=True)
class PipelineConfig:
    """Filesystem configuration; `root` can point at isolated test data."""

    root: Path = ROOT
    enforce_baseline: bool = True

    @property
    def raw_dir(self) -> Path:
        return self.root / "data" / "raw"

    @property
    def sales_csv(self) -> Path:
        return self.raw_dir / "sales.csv"

    @property
    def operations_db(self) -> Path:
        return self.raw_dir / "retail_operations.db"

    @property
    def processed_dir(self) -> Path:
        return self.root / "data" / "processed"

    @property
    def quarantine_dir(self) -> Path:
        return self.root / "data" / "quarantine"

    @property
    def evidence_dir(self) -> Path:
        return self.root / "evidence" / "03_data_ingestion"
