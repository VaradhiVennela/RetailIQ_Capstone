"""Verify container data checks against the validated local baseline."""

from pathlib import Path

from scripts.container_support import EXPECTED_FINANCIAL_TOTALS, verify_analytical_data

ROOT = Path(__file__).resolve().parents[1]


def test_container_data_validation_checks_gold_counts_and_financial_totals():
    report = verify_analytical_data(ROOT)

    assert report["gold_dataset_count"] == 9
    assert set(report["gold_record_counts"]) == {
        "dim_customer",
        "dim_date",
        "dim_product",
        "fact_returns",
        "fact_sales",
        "mart_monthly_sales",
        "mart_product_performance",
        "mart_regional_sales",
        "mart_revenue_summary",
    }
    assert report["financial_totals"] == {
        key: format(value, "f")
        for key, value in EXPECTED_FINANCIAL_TOTALS.items()
    }
