"""Reusable synthetic source fixtures for ingestion tests."""

import csv
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from ingestion.config import TABLE_COLUMNS


def synthetic_records() -> dict[str, list[dict[str, Any]]]:
    return {
        "customers": [
            {
                "customer_id": "C0001",
                "customer_segment": "Standard",
                "city": "Ashford",
                "region": "North",
                "join_date": "2025-01-01",
            },
            {
                "customer_id": "C0002",
                "customer_segment": "Premium",
                "city": "Brookhaven",
                "region": "West",
                "join_date": "2025-01-01",
            },
        ],
        "products": [
            {
                "product_id": "P0001",
                "product_name": "Synthetic Home Item 001",
                "category": "Home",
                "unit_price": "10.00",
                "unit_cost": "4.00",
            },
            {
                "product_id": "P0002",
                "product_name": "Synthetic Sports Item 002",
                "category": "Sports",
                "unit_price": "20.00",
                "unit_cost": "12.00",
            },
        ],
        "sales": [
            {
                "sale_id": "S000001",
                "customer_id": "C0001",
                "product_id": "P0001",
                "sale_date": "2025-01-02",
                "quantity": "2",
                "unit_price": "10.00",
                "gross_amount": "20.00",
                "payment_method": "Card",
            },
            {
                "sale_id": "S000002",
                "customer_id": "C0002",
                "product_id": "P0002",
                "sale_date": "2025-01-05",
                "quantity": "1",
                "unit_price": "20.00",
                "gross_amount": "20.00",
                "payment_method": "Cash",
            },
        ],
        "returns": [
            {
                "return_id": "R0001",
                "sale_id": "S000001",
                "return_date": "2025-01-03",
                "return_quantity": "1",
                "refund_amount": "10.00",
                "return_reason": "Not as expected",
            },
            {
                "return_id": "R0002",
                "sale_id": "S000002",
                "return_date": "2025-01-06",
                "return_quantity": "1",
                "refund_amount": "20.00",
                "return_reason": "Size or fit",
            },
        ],
    }


def write_synthetic_sources(
    root: Path, records: dict[str, list[dict[str, Any]]] | None = None
) -> None:
    records = records or synthetic_records()
    raw_dir = root / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    with (raw_dir / "sales.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=TABLE_COLUMNS["sales"])
        writer.writeheader()
        writer.writerows(records["sales"])

    database = raw_dir / "retail_operations.db"
    with sqlite3.connect(database) as connection:
        for table in ("customers", "products", "returns"):
            columns = TABLE_COLUMNS[table]
            definitions = ", ".join(f'"{column}" TEXT' for column in columns)
            placeholders = ", ".join("?" for _ in columns)
            connection.execute(
                f'CREATE TABLE "{table}" ({definitions})'
            )
            connection.executemany(
                f'INSERT INTO "{table}" VALUES ({placeholders})',
                [
                    tuple(record.get(column) for column in columns)
                    for record in records[table]
                ],
            )


@pytest.fixture
def synthetic_sources() -> dict[str, pd.DataFrame]:
    """Return fresh, mutable synthetic data frames for validation tests."""
    return {
        table: pd.DataFrame(records, columns=TABLE_COLUMNS[table])
        for table, records in synthetic_records().items()
    }


@pytest.fixture
def synthetic_record_factory():
    return synthetic_records


@pytest.fixture
def synthetic_source_writer():
    return write_synthetic_sources
