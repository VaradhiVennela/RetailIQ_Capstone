"""Deterministic parquet staging writes."""

import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from ingestion.config import TABLE_COLUMNS

DATE_FIELDS = {
    "customers": {"join_date"},
    "sales": {"sale_date"},
    "returns": {"return_date"},
    "products": set(),
}

QUANTITY_FIELDS = {
    "sales": {"quantity"},
    "returns": {"return_quantity"},
    "customers": set(),
    "products": set(),
}

MONEY_FIELDS = {
    "products": {"unit_price", "unit_cost"},
    "sales": {"unit_price", "gross_amount"},
    "returns": {"refund_amount"},
    "customers": set(),
}


def _typed_frame(table: str, records: list[dict[str, Any]]) -> pd.DataFrame:
    columns = TABLE_COLUMNS[table]
    typed_records = []
    for record in records:
        typed_record = {}
        for column in columns:
            value = record[column]
            if column in DATE_FIELDS[table]:
                typed_record[column] = date.fromisoformat(str(value))
            elif column in QUANTITY_FIELDS[table]:
                typed_record[column] = int(value)
            elif column in MONEY_FIELDS[table]:
                typed_record[column] = Decimal(str(value))
            else:
                typed_record[column] = str(value)
        typed_records.append(typed_record)
    return pd.DataFrame(typed_records, columns=columns)


def load_parquet(
    accepted: dict[str, list[dict[str, Any]]], output_dir: Path
) -> dict[str, Path]:
    """Replace all staging outputs from accepted records using atomic file swaps."""
    output_dir.mkdir(parents=True, exist_ok=True)
    temporary_paths: dict[str, Path] = {}
    output_paths: dict[str, Path] = {}
    try:
        for table, records in accepted.items():
            output_path = output_dir / f"{table}.parquet"
            temporary_path = output_dir / f".{table}.{uuid4().hex}.tmp.parquet"
            _typed_frame(table, records).to_parquet(
                temporary_path, engine="pyarrow", index=False
            )
            temporary_paths[table] = temporary_path
            output_paths[table] = output_path
        for table, temporary_path in temporary_paths.items():
            os.replace(temporary_path, output_paths[table])
        return output_paths
    finally:
        for temporary_path in temporary_paths.values():
            if temporary_path.exists():
                temporary_path.unlink()
