"""Focused record validation and quarantine coverage."""

import pandas as pd
import pytest

from ingestion.validate import validate_sources


def quarantined_rules(result, table: str, identifier: str) -> set[str]:
    records = [
        record
        for record in result.quarantined
        if record["source_table"] == table
        and record["record_identifier"] == identifier
    ]
    return {
        rule for record in records for rule in record["failed_validation_rules"]
    }


def test_valid_synthetic_records_are_accepted(synthetic_sources):
    result = validate_sources(synthetic_sources, "test-run", "2026-12-16T00:00:00+00:00")

    assert result.accepted_counts == {
        "customers": 2,
        "products": 2,
        "sales": 2,
        "returns": 2,
    }
    assert result.rejected_counts == {
        "customers": 0,
        "products": 0,
        "sales": 0,
        "returns": 0,
    }
    assert result.quarantined == []


@pytest.mark.parametrize(
    ("table", "row_index", "updates", "expected_rule", "identifier"),
    [
        (
            "sales",
            0,
            {"quantity": "0"},
            "non_positive_quantity:quantity",
            "S000001",
        ),
        (
            "sales",
            0,
            {"sale_date": "not-a-date"},
            "invalid_date:sale_date",
            "S000001",
        ),
        (
            "sales",
            0,
            {"customer_id": "C4040"},
            "invalid_foreign_key:customer_id",
            "S000001",
        ),
        (
            "sales",
            0,
            {"gross_amount": "19.99"},
            "incorrect_gross_amount",
            "S000001",
        ),
        (
            "sales",
            0,
            {"sale_date": "2024-12-31"},
            "customer_join_date_after_sale",
            "S000001",
        ),
        (
            "sales",
            0,
            {"sale_date": "2026-01-01"},
            "sale_date_outside_2025",
            "S000001",
        ),
        (
            "products",
            0,
            {"unit_cost": "10.00"},
            "product_cost_not_below_price",
            "P0001",
        ),
        (
            "returns",
            0,
            {"refund_amount": "9.99"},
            "incorrect_refund_amount",
            "R0001",
        ),
        (
            "returns",
            0,
            {"return_quantity": "3"},
            "return_quantity_exceeds_purchased",
            "R0001",
        ),
        (
            "returns",
            0,
            {"return_date": "2025-01-01"},
            "return_date_before_sale",
            "R0001",
        ),
    ],
)
def test_invalid_records_are_rejected(
    synthetic_sources, table, row_index, updates, expected_rule, identifier
):
    for column, value in updates.items():
        synthetic_sources[table].loc[row_index, column] = value

    result = validate_sources(synthetic_sources, "test-run", "2026-12-16T00:00:00+00:00")

    assert expected_rule in quarantined_rules(result, table, identifier)
    assert result.rejected_counts[table] >= 1


def test_duplicate_primary_keys_reject_every_duplicate(synthetic_sources):
    duplicate = synthetic_sources["sales"].iloc[[0]]
    synthetic_sources["sales"] = pd.concat(
        [synthetic_sources["sales"], duplicate], ignore_index=True
    )

    result = validate_sources(synthetic_sources, "duplicate-run", "2026-12-16T00:00:00+00:00")

    assert result.rejected_counts["sales"] == 2
    assert result.failure_counts["duplicate_primary_key"] == 2
    assert result.accepted_counts["sales"] == 1


def test_null_required_field_is_rejected(synthetic_sources):
    synthetic_sources["customers"].loc[0, "city"] = None

    result = validate_sources(synthetic_sources, "null-run", "2026-12-16T00:00:00+00:00")

    assert "null_required_field:city" in quarantined_rules(
        result, "customers", "C0001"
    )
    assert result.rejected_counts["customers"] == 1


def test_missing_required_column_is_reported_and_rows_quarantined(synthetic_sources):
    synthetic_sources["sales"] = synthetic_sources["sales"].drop(
        columns=["payment_method"]
    )

    result = validate_sources(synthetic_sources, "schema-run", "2026-12-16T00:00:00+00:00")

    assert result.schema_errors == ["sales: missing required column payment_method"]
    assert result.rejected_counts["sales"] == 2
    assert all(
        "missing_required_column:payment_method"
        in record["failed_validation_rules"]
        for record in result.quarantined
        if record["source_table"] == "sales"
    )


def test_duplicate_and_multiple_failures_quarantine_each_row_once(synthetic_sources):
    synthetic_sources["sales"].loc[0, "quantity"] = "0"
    synthetic_sources["sales"].loc[0, "gross_amount"] = "999.00"
    synthetic_sources["sales"].loc[0, "customer_id"] = "C4040"

    result = validate_sources(synthetic_sources, "multi-error", "2026-12-16T00:00:00+00:00")
    invalid_sale = [
        record
        for record in result.quarantined
        if record["source_table"] == "sales"
        and record["record_identifier"] == "S000001"
    ]

    assert len(invalid_sale) == 1
    assert {
        "non_positive_quantity:quantity",
        "incorrect_gross_amount",
        "invalid_foreign_key:customer_id",
    }.issubset(invalid_sale[0]["failed_validation_rules"])
    assert result.rejected_counts["sales"] == len(
        [record for record in result.quarantined if record["source_table"] == "sales"]
    )


def test_return_to_rejected_sale_is_invalid_foreign_key(synthetic_sources):
    synthetic_sources["sales"].loc[0, "gross_amount"] = "0.00"

    result = validate_sources(synthetic_sources, "dependent-run", "2026-12-16T00:00:00+00:00")

    assert "invalid_foreign_key:sale_id" in quarantined_rules(
        result, "returns", "R0001"
    )
    assert result.rejected_counts["returns"] == 1
