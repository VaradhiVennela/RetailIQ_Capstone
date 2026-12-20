"""Load and validate baseline or business-enriched Gold schema metadata."""

import json
from pathlib import Path
from typing import Any, Literal

import duckdb

from ai_assistant.nlqa.errors import NLQAError

ROOT = Path(__file__).resolve().parents[2]
METADATA_DIR = Path(__file__).resolve().parent / "metadata"
MetadataVariant = Literal["baseline", "enhanced"]


def load_metadata(
    variant: MetadataVariant,
    *,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Read metadata JSON and ensure its physical schemas match DuckDB."""
    metadata_path = METADATA_DIR / f"{variant}.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise NLQAError(f"Could not load {variant} schema metadata: {error}") from error
    if metadata.get("variant") != variant or not isinstance(
        metadata.get("tables"), dict
    ):
        raise NLQAError(f"Invalid {variant} schema metadata structure.")
    if database_path is not None:
        validate_metadata_schema(metadata, database_path)
    return metadata


def schema_projection(metadata: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """Return only physical table/column/type definitions for comparison."""
    return {
        table_name: [
            (column["name"], column["type"])
            for column in table["columns"]
        ]
        for table_name, table in metadata["tables"].items()
    }


def validate_metadata_schema(metadata: dict[str, Any], database_path: Path) -> None:
    """Fail closed if configured Gold names or types drift from DuckDB."""
    if not database_path.is_file():
        raise NLQAError(f"Validated DuckDB warehouse is missing: {database_path}")
    try:
        with duckdb.connect(str(database_path), read_only=True) as connection:
            for table_name, table in metadata["tables"].items():
                actual = connection.execute(
                    """
                    select column_name, data_type
                    from information_schema.columns
                    where table_schema = 'main' and table_name = ?
                    order by ordinal_position
                    """,
                    [table_name],
                ).fetchall()
                expected = [
                    (column["name"], column["type"])
                    for column in table["columns"]
                ]
                if not actual:
                    raise NLQAError(f"Gold table main.{table_name} is missing.")
                if actual != expected:
                    raise NLQAError(
                        f"Metadata schema for main.{table_name} differs from DuckDB."
                    )
    except duckdb.Error as error:
        raise NLQAError(f"Could not validate DuckDB Gold schemas: {error}") from error
