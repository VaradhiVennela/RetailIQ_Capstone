"""Record-level data quality checks and quarantine construction."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from ingestion.config import (
    PRIMARY_KEYS,
    REPORT_TABLE_ORDER,
    TABLE_COLUMNS,
    TABLE_ORDER,
)

DATE_COLUMNS = {
    "customers": ("join_date",),
    "sales": ("sale_date",),
    "returns": ("return_date",),
    "products": (),
}

QUANTITY_COLUMNS = {
    "sales": ("quantity",),
    "returns": ("return_quantity",),
}

MONEY_COLUMNS = {
    "products": ("unit_price", "unit_cost"),
    "sales": ("unit_price", "gross_amount"),
    "returns": ("refund_amount",),
}


@dataclass
class ValidationResult:
    accepted: dict[str, list[dict[str, Any]]]
    quarantined: list[dict[str, Any]]
    source_counts: dict[str, int]
    accepted_counts: dict[str, int]
    rejected_counts: dict[str, int]
    failure_counts: dict[str, int]
    schema_errors: list[str] = field(default_factory=list)


def _is_null(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _text(value: Any) -> str:
    return str(value).strip()


def _parse_date(value: Any) -> date:
    text = _text(value)
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError(f"Date is not canonical ISO format: {text!r}")
    return parsed


def _parse_quantity(value: Any) -> int:
    text = _text(value)
    quantity = int(text)
    if str(quantity) != text:
        raise ValueError(f"Quantity is not an integer: {text!r}")
    return quantity


def _parse_money(value: Any) -> Decimal:
    amount = Decimal(_text(value))
    if not amount.is_finite():
        raise InvalidOperation
    return amount


def validate_sources(
    sources: dict[str, pd.DataFrame],
    run_id: str,
    timestamp: str,
) -> ValidationResult:
    """Validate all tables in dependency order and quarantine each row once."""
    accepted: dict[str, list[dict[str, Any]]] = {name: [] for name in TABLE_ORDER}
    quarantined: list[dict[str, Any]] = []
    failure_counts: Counter[str] = Counter()
    source_counts: dict[str, int] = {}
    rejected_counts: dict[str, int] = {name: 0 for name in TABLE_ORDER}
    schema_errors: list[str] = []
    row_state: dict[str, list[dict[str, Any]]] = {}

    def reject(
        table: str,
        index: int,
        row: dict[str, Any],
        rules: set[str],
    ) -> None:
        if not rules:
            return
        key = PRIMARY_KEYS[table]
        identifier = row.get(key)
        if _is_null(identifier):
            identifier = f"row-{index + 1:06d}"
        normalized_rules = sorted(rules)
        quarantined.append(
            {
                "source_table": table,
                "record_identifier": _text(identifier),
                "rejection_reason": "; ".join(normalized_rules),
                "failed_validation_rules": normalized_rules,
                "run_id": run_id,
                "timestamp": timestamp,
            }
        )
        rejected_counts[table] += 1
        failure_counts.update(normalized_rules)

    for table in REPORT_TABLE_ORDER:
        if table not in sources:
            raise ValueError(f"Missing extracted source table {table!r}.")
        frame = sources[table]
        if not isinstance(frame, pd.DataFrame):
            raise TypeError(f"Source {table!r} must be a pandas DataFrame.")
        expected = TABLE_COLUMNS[table]
        missing_columns = [column for column in expected if column not in frame.columns]
        if missing_columns:
            schema_errors.extend(
                f"{table}: missing required column {column}"
                for column in missing_columns
            )
        rows = frame.to_dict(orient="records")
        source_counts[table] = len(rows)
        states = []
        key = PRIMARY_KEYS[table]
        for index, row in enumerate(rows):
            rules: set[str] = {
                f"missing_required_column:{column}" for column in missing_columns
            }
            parsed: dict[str, Any] = {}
            for column in expected:
                if column not in row:
                    continue
                value = row[column]
                if _is_null(value):
                    rules.add(f"null_required_field:{column}")
                    continue
                if column in DATE_COLUMNS[table]:
                    try:
                        parsed[column] = _parse_date(value)
                    except (TypeError, ValueError):
                        rules.add(f"invalid_date:{column}")
                elif column in QUANTITY_COLUMNS.get(table, ()):
                    try:
                        parsed[column] = _parse_quantity(value)
                    except (TypeError, ValueError):
                        rules.add(f"invalid_quantity:{column}")
                    else:
                        if parsed[column] <= 0:
                            rules.add(f"non_positive_quantity:{column}")
                elif column in MONEY_COLUMNS.get(table, ()):
                    try:
                        parsed[column] = _parse_money(value)
                    except (InvalidOperation, TypeError, ValueError):
                        rules.add(f"invalid_money:{column}")
            states.append(
                {"index": index, "row": row, "parsed": parsed, "rules": rules}
            )

        identifiers = [
            _text(state["row"].get(key))
            for state in states
            if not _is_null(state["row"].get(key))
        ]
        duplicates = {
            identifier
            for identifier, count in Counter(identifiers).items()
            if count > 1
        }
        for state in states:
            if not _is_null(state["row"].get(key)) and _text(state["row"][key]) in duplicates:
                state["rules"].add("duplicate_primary_key")
        row_state[table] = states

    def add_accepted(table: str, state: dict[str, Any]) -> None:
        row = state["row"]
        accepted[table].append({column: row.get(column) for column in TABLE_COLUMNS[table]})

    customer_by_id: dict[str, date] = {}
    for state in row_state["customers"]:
        row = state["row"]
        rules = state["rules"]
        if not rules:
            add_accepted("customers", state)
            customer_by_id[_text(row["customer_id"])] = state["parsed"]["join_date"]
        else:
            reject("customers", state["index"], row, rules)

    product_by_id: dict[str, dict[str, Decimal]] = {}
    for state in row_state["products"]:
        row = state["row"]
        parsed = state["parsed"]
        rules = state["rules"]
        if (
            "unit_price" in parsed
            and "unit_cost" in parsed
            and parsed["unit_cost"] >= parsed["unit_price"]
        ):
            rules.add("product_cost_not_below_price")
        if not rules:
            add_accepted("products", state)
            product_by_id[_text(row["product_id"])] = parsed
        else:
            reject("products", state["index"], row, rules)

    sale_by_id: dict[str, dict[str, Any]] = {}
    for state in row_state["sales"]:
        row = state["row"]
        parsed = state["parsed"]
        rules = state["rules"]
        customer_id = _text(row.get("customer_id", ""))
        product_id = _text(row.get("product_id", ""))
        customer_join_date = customer_by_id.get(customer_id)
        if customer_join_date is None:
            rules.add("invalid_foreign_key:customer_id")
        elif "sale_date" in parsed:
            if not date(2025, 1, 1) <= parsed["sale_date"] <= date(2025, 12, 31):
                rules.add("sale_date_outside_2025")
            if customer_join_date > parsed["sale_date"]:
                rules.add("customer_join_date_after_sale")
        if product_id not in product_by_id:
            rules.add("invalid_foreign_key:product_id")
        if (
            all(name in parsed for name in ("quantity", "unit_price", "gross_amount"))
            and parsed["gross_amount"] != parsed["quantity"] * parsed["unit_price"]
        ):
            rules.add("incorrect_gross_amount")
        if not rules:
            add_accepted("sales", state)
            sale_by_id[_text(row["sale_id"])] = {
                **parsed,
                "customer_id": customer_id,
                "product_id": product_id,
            }
        else:
            reject("sales", state["index"], row, rules)

    for state in row_state["returns"]:
        row = state["row"]
        parsed = state["parsed"]
        rules = state["rules"]
        sale_id = _text(row.get("sale_id", ""))
        sale = sale_by_id.get(sale_id)
        if sale is None:
            rules.add("invalid_foreign_key:sale_id")
        else:
            if "return_date" in parsed and parsed["return_date"] < sale["sale_date"]:
                rules.add("return_date_before_sale")
            return_quantity = parsed.get("return_quantity")
            if return_quantity is not None and return_quantity > sale["quantity"]:
                rules.add("return_quantity_exceeds_purchased")
            if (
                return_quantity is not None
                and "refund_amount" in parsed
                and "unit_price" in sale
                and parsed["refund_amount"] != return_quantity * sale["unit_price"]
            ):
                rules.add("incorrect_refund_amount")
        if not rules:
            add_accepted("returns", state)
        else:
            reject("returns", state["index"], row, rules)

    accepted_counts = {table: len(rows) for table, rows in accepted.items()}
    for table in TABLE_ORDER:
        if accepted_counts[table] + rejected_counts[table] != source_counts[table]:
            raise AssertionError(f"Record reconciliation failed for {table}.")

    return ValidationResult(
        accepted=accepted,
        quarantined=quarantined,
        source_counts=source_counts,
        accepted_counts=accepted_counts,
        rejected_counts=rejected_counts,
        failure_counts=dict(sorted(failure_counts.items())),
        schema_errors=schema_errors,
    )
