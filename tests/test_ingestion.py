"""Extraction, quarantine, loading, audit, and idempotency tests."""

import json
import shutil
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from ingestion.config import BASELINE_COUNTS, BASELINE_TOTALS, PipelineConfig
from ingestion.extract import extract_sources
from ingestion.pipeline import PipelineExecutionError, main, run

ROOT = Path(__file__).resolve().parents[1]


def test_extracts_all_committed_synthetic_sources():
    sources = extract_sources(PipelineConfig())

    assert {table: len(frame) for table, frame in sources.items()} == BASELINE_COUNTS


def test_missing_sources_are_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="Sales CSV source"):
        extract_sources(PipelineConfig(root=tmp_path))


def test_missing_sqlite_table_is_reported(tmp_path):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    (raw_dir / "sales.csv").write_text("sale_id\n", encoding="utf-8")
    (raw_dir / "retail_operations.db").touch()

    with pytest.raises(ValueError, match="missing tables"):
        extract_sources(PipelineConfig(root=tmp_path))


def test_pipeline_quarantines_each_rejected_source_record_once(
    tmp_path, synthetic_record_factory, synthetic_source_writer
):
    records = synthetic_record_factory()
    records["sales"][0].update(
        {"customer_id": "C4040", "quantity": "0", "gross_amount": "999.00"}
    )
    synthetic_source_writer(tmp_path, records)
    config = PipelineConfig(root=tmp_path, enforce_baseline=False)

    report = run(config)

    assert report["pipeline_status"] == "completed_with_rejections"
    assert report["record_count_reconciliation"]["sales"] == {
        "source_count": 2,
        "accepted_count": 1,
        "rejected_count": 1,
        "reconciles": True,
    }
    quarantine_path = tmp_path / report["quarantine_file"]
    quarantined = [
        json.loads(line)
        for line in quarantine_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(quarantined) == 2
    sale_rejections = [
        record for record in quarantined if record["source_table"] == "sales"
    ]
    assert len(sale_rejections) == 1
    assert set(sale_rejections[0]["failed_validation_rules"]) >= {
        "invalid_foreign_key:customer_id",
        "non_positive_quantity:quantity",
        "incorrect_gross_amount",
    }
    assert sale_rejections[0]["run_id"] == report["run_id"]
    assert sale_rejections[0]["timestamp"] == report["started_at_utc"]
    assert (tmp_path / "data" / "processed" / "sales.parquet").is_file()


def test_failed_execution_has_nonzero_cli_status_and_audit(tmp_path, capsys):
    status = main(PipelineConfig(root=tmp_path))

    assert status != 0
    assert "Ingestion failed" in capsys.readouterr().err
    summary = json.loads(
        (tmp_path / "evidence" / "03_data_ingestion" / "ingestion_summary.json")
        .read_text(encoding="utf-8")
    )
    assert summary["pipeline_status"] == "failed"
    assert summary["error"]["type"] == "FileNotFoundError"
    assert (tmp_path / summary["quarantine_file"]).is_file()


def test_clean_baseline_loads_parquet_and_is_idempotent(tmp_path):
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    shutil.copy2(ROOT / "data" / "raw" / "sales.csv", raw_dir / "sales.csv")
    shutil.copy2(
        ROOT / "data" / "raw" / "retail_operations.db",
        raw_dir / "retail_operations.db",
    )
    config = PipelineConfig(root=tmp_path)

    first = run(config)
    first_contents = {
        table: pd.read_parquet(tmp_path / "data" / "processed" / f"{table}.parquet")
        for table in BASELINE_COUNTS
    }
    second = run(config)
    second_contents = {
        table: pd.read_parquet(tmp_path / "data" / "processed" / f"{table}.parquet")
        for table in BASELINE_COUNTS
    }

    assert first["pipeline_status"] == second["pipeline_status"] == "completed"
    assert first["financial_totals"] == second["financial_totals"] == {
        "gross_revenue": BASELINE_TOTALS["gross_revenue"],
        "refunds": BASELINE_TOTALS["refunds"],
        "net_revenue": BASELINE_TOTALS["net_revenue"],
    }
    assert first["baseline_reconciliation"]["matches"] is True
    for table, frame in first_contents.items():
        key = {
            "sales": "sale_id",
            "customers": "customer_id",
            "products": "product_id",
            "returns": "return_id",
        }[table]
        assert len(frame) == BASELINE_COUNTS[table]
        assert frame[key].is_unique
        pd.testing.assert_frame_equal(frame, second_contents[table])
    assert isinstance(first_contents["sales"].loc[0, "gross_amount"], Decimal)
    assert first_contents["sales"].loc[0, "gross_amount"].as_tuple().exponent == -2
    run_reports = list((tmp_path / "evidence" / "03_data_ingestion" / "runs").glob("*.json"))
    assert len(run_reports) == 2


def test_run_raises_with_report_for_missing_source(tmp_path):
    with pytest.raises(PipelineExecutionError) as error:
        run(PipelineConfig(root=tmp_path))

    assert error.value.report["pipeline_status"] == "failed"
