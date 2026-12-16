"""Write per-run quarantine and audit evidence."""

import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from ingestion.config import PipelineConfig


def write_quarantine(
    config: PipelineConfig,
    timestamp: str,
    run_id: str,
    records: list[dict[str, Any]],
) -> Path:
    """Write one JSON Lines quarantine file for this run, including empty runs."""
    directory = config.quarantine_dir
    directory.mkdir(parents=True, exist_ok=True)
    stamp = timestamp.replace("-", "").replace(":", "").replace(".", "")
    path = directory / f"rejections_{stamp}_{run_id}.jsonl"
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for record in records:
            output.write(json.dumps(record, sort_keys=True) + "\n")
    return path


def write_audit(config: PipelineConfig, report: dict[str, Any]) -> Path:
    """Save both the latest summary and a unique timestamped run report."""
    directory = config.evidence_dir
    runs_dir = directory / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = report["started_at_utc"]
    stamp = timestamp.replace("-", "").replace(":", "").replace(".", "")
    run_path = runs_dir / f"{stamp}_{report['run_id']}.json"
    summary_path = directory / "ingestion_summary.json"
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"

    for path in (run_path, summary_path):
        temporary_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temporary_path.write_text(payload, encoding="utf-8")
            os.replace(temporary_path, path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
    return run_path
