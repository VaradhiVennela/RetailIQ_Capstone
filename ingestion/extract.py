"""Read synthetic source data into schema-neutral string data frames."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from ingestion.config import PipelineConfig

SQLITE_TABLES = ("customers", "products", "returns")


def extract_sales(path: Path) -> pd.DataFrame:
    """Extract CSV sales while retaining original values for validation."""
    if not path.is_file():
        raise FileNotFoundError(f"Sales CSV source does not exist: {path}")
    return pd.read_csv(path, dtype="string", keep_default_na=False)


def extract_sqlite_tables(path: Path) -> dict[str, pd.DataFrame]:
    """Extract customers, products, and returns with a reliably closed handle."""
    if not path.is_file():
        raise FileNotFoundError(f"Retail operations database does not exist: {path}")

    with closing(sqlite3.connect(path)) as connection:
        available = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing = sorted(set(SQLITE_TABLES) - available)
        if missing:
            raise ValueError(f"SQLite source is missing tables: {', '.join(missing)}")
        return {
            table: pd.read_sql_query(
                f'SELECT * FROM "{table}"',
                connection,
                dtype="string",
                coerce_float=False,
            )
            for table in SQLITE_TABLES
        }


def extract_sources(
    config: PipelineConfig | None = None,
) -> dict[str, pd.DataFrame]:
    """Extract all source tables and return them keyed by canonical name."""
    config = config or PipelineConfig()
    sources = {"sales": extract_sales(config.sales_csv)}
    sources.update(extract_sqlite_tables(config.operations_db))
    return sources
