"""Tests for reading and filtering persisted telemetry without fabricated data."""

import json
from datetime import date

from apps.retailiq_monitor import _filtered_records, _read_records


def test_missing_log_and_malformed_lines_are_reported(tmp_path):
    path = tmp_path / "not-created.jsonl"

    assert _read_records(path) == ([], 0)

    path.write_text(
        json.dumps(
            {
                "timestamp_utc": "2026-12-18T12:00:00+00:00",
                "trace_id": "trace-1",
                "traffic_type": "offline",
            }
        )
        + "\nnot-json\n",
        encoding="utf-8",
    )
    records, invalid_lines = _read_records(path)

    assert len(records) == 1
    assert records[0]["trace_id"] == "trace-1"
    assert invalid_lines == 1


def test_dashboard_filters_only_records_within_selected_date_and_type():
    records = [
        {
            "timestamp_utc": "2026-12-18T12:00:00+00:00",
            "traffic_type": "offline",
            "request_route": "sql",
        },
        {
            "timestamp_utc": "2026-12-17T12:00:00+00:00",
            "traffic_type": "live",
            "request_route": "rag",
        },
    ]

    selected = _filtered_records(
        records,
        (date(2026, 12, 18), date(2026, 12, 18)),
        "offline",
        "sql",
    )

    assert selected == [records[0]]
