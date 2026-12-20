import csv
import json

from scripts.final_validation import (
    _inventory_status,
    _quality_gate_evidence,
    _write_evidence_inventory,
)


def test_evidence_status_reflects_failed_evaluation(tmp_path):
    report_path = tmp_path / "evaluation.json"
    report_path.write_text(
        json.dumps({"acceptance_passed": False}),
        encoding="utf-8",
    )

    assert _inventory_status(report_path) == (
        "FAIL",
        "Stored evaluation did not meet its acceptance gates.",
    )


def test_ruff_evidence_accepts_windows_utf16_output(tmp_path):
    output_path = tmp_path / "ruff-output.txt"
    output_path.write_text("All checks passed!", encoding="utf-16")

    assert _inventory_status(output_path) == ("PASS", None)


def test_quality_gate_aggregates_pytest_junit_suites(tmp_path):
    output_dir = tmp_path / "evidence" / "19_final_validation"
    output_dir.mkdir(parents=True)
    (output_dir / "pytest-junit.xml").write_text(
        '<testsuites><testsuite tests="3" failures="0" errors="0" skipped="1"/></testsuites>',
        encoding="utf-8",
    )
    (output_dir / "ruff-output.txt").write_text("All checks passed!", encoding="utf-8")

    evidence = _quality_gate_evidence(tmp_path)

    assert evidence["pytest"] == {
        "tests": 3,
        "passed": 2,
        "failures": 0,
        "errors": 0,
        "skipped": 1,
        "junit_path": "evidence/19_final_validation/pytest-junit.xml",
    }


def test_evidence_inventory_marks_empty_activity_folder_unverified(tmp_path):
    evidence_directory = tmp_path / "evidence" / "09_powerbi_dashboard"
    evidence_directory.mkdir(parents=True)

    index_path, manifest_path, row_count, empty_directories = (
        _write_evidence_inventory(tmp_path)
    )

    with manifest_path.open(encoding="utf-8", newline="") as manifest:
        rows = list(csv.DictReader(manifest))
    empty_row = next(row for row in rows if row["relative_file_path"] == "evidence/09_powerbi_dashboard/")

    assert index_path.is_file()
    assert row_count == 1
    assert empty_directories == ["evidence/09_powerbi_dashboard"]
    assert empty_row["verification_status"] == "NOT_VERIFIED"
    assert "no durable artifact" in empty_row["missing_evidence_notes"].casefold()
