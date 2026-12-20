"""Read-only parameterized execution for the approved query catalogue."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from ai_assistant.nlqa.errors import NLQAError, UnsupportedQuestionError
from ai_assistant.nlqa.query_catalog import (
    QUERY_CATALOG,
    QueryTemplate,
    validate_selection,
)
from ai_assistant.nlqa.schema_metadata import ROOT


@dataclass(frozen=True)
class QueryExecution:
    query_id: str
    sql_template: str
    parameters: tuple[str, ...]
    rows: list[dict[str, Any]]


def json_value(value: Any) -> Any:
    """Normalize DuckDB values without losing exact DECIMAL values."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 10)
    return value


def execute_template(
    query_id: str,
    parameters: dict[str, Any],
    *,
    database_path: Path | None = None,
) -> QueryExecution:
    """Execute one catalogued query using DuckDB's read-only connection mode."""
    template, bind_values = validate_selection(query_id, parameters)
    warehouse = database_path or ROOT / "data" / "warehouse" / "retailiq.duckdb"
    if not warehouse.is_file():
        raise NLQAError(f"Validated DuckDB warehouse is missing: {warehouse}")
    try:
        connection = duckdb.connect(str(warehouse), read_only=True)
        try:
            cursor = connection.execute(template.sql, bind_values)
            column_names = [description[0] for description in cursor.description]
            rows = [
                {
                    column: json_value(value)
                    for column, value in zip(column_names, row, strict=True)
                }
                for row in cursor.fetchall()
            ]
        finally:
            connection.close()
    except duckdb.Error as error:
        raise NLQAError(
            f"Approved query {template.query_id!r} failed in read-only DuckDB: {error}"
        ) from error
    return QueryExecution(
        query_id=template.query_id,
        sql_template=template.sql.strip(),
        parameters=bind_values,
        rows=rows,
    )


def validate_catalog_template(template: QueryTemplate) -> None:
    """Validate a catalog entry's SQL before adding it to the executor."""
    from ai_assistant.nlqa.query_catalog import validate_read_only_sql

    validate_read_only_sql(template.sql)


def execute_selection(selection: Any, *, database_path: Path | None = None) -> QueryExecution:
    """Validate model-shaped data before selecting a static approved template."""
    if getattr(selection, "query_id", None) == "unsupported":
        raise UnsupportedQuestionError(
            getattr(selection, "unsupported_reason", None)
            or "The question is not supported."
        )
    query_id = getattr(selection, "query_id", None)
    parameters = getattr(selection, "parameters", None)
    if not isinstance(query_id, str):
        raise NLQAError("Query ID must be a string.")
    if query_id not in QUERY_CATALOG:
        raise NLQAError(f"Unknown approved query ID: {query_id!r}.")
    if not isinstance(parameters, dict):
        raise NLQAError("Query parameters must be an object.")
    return execute_template(query_id, parameters, database_path=database_path)
