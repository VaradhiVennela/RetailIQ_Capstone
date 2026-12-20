"""Generate traceable analytical Markdown references from verified Gold files."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pyarrow import parquet

from ai_assistant.rag.config import RAGConfig
from ingestion.config import BASELINE_TOTALS
from scripts.export_gold import DATASETS as GOLD_DATASETS


class KnowledgeBuildError(ValueError):
    """Raised when successful Gold provenance cannot be verified."""


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise KnowledgeBuildError(f"Required {label} is missing: {path}") from error
    except json.JSONDecodeError as error:
        raise KnowledgeBuildError(f"Required {label} is invalid JSON: {path}") from error
    if not isinstance(value, dict):
        raise KnowledgeBuildError(f"Required {label} must contain a JSON object.")
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verified_gold(config: RAGConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    root = config.project_root
    manifest = _read_json(config.gold_dir / "manifest.json", "Gold manifest")
    run_id = manifest.get("pipeline_run_id")
    datasets = manifest.get("datasets")
    if not isinstance(run_id, str) or not run_id or not isinstance(datasets, dict):
        raise KnowledgeBuildError("Gold manifest lacks run provenance or datasets.")
    if set(datasets) != set(GOLD_DATASETS):
        raise KnowledgeBuildError("Gold manifest does not describe the nine dbt exports.")
    run_paths = list(
        (root / "evidence" / "07_orchestration" / "runs").glob(f"*{run_id}*.json")
    )
    if len(run_paths) != 1:
        raise KnowledgeBuildError(
            "Gold manifest must match exactly one orchestration report."
        )
    report = _read_json(run_paths[0], "orchestration run report")
    if (
        report.get("pipeline_run_id") != run_id
        or report.get("overall_pipeline_status") != "completed"
        or report.get("gold_manifest_published") is not True
        or report.get("gold_manifest_path") != "data/gold/manifest.json"
        or report.get("financial_reconciliation", {}).get("status") != "passed"
    ):
        raise KnowledgeBuildError("Gold exports are not from a successful pipeline run.")
    if (
        report.get("financial_reconciliation", {}).get("financial_totals")
        != manifest.get("financial_totals")
    ):
        raise KnowledgeBuildError("Gold manifest totals differ from the run report.")

    for dataset_name in GOLD_DATASETS:
        entry = datasets[dataset_name]
        path = config.gold_dir / f"{dataset_name}.parquet"
        if not path.is_file():
            raise KnowledgeBuildError(f"Gold export is missing: {path}")
        if parquet.read_metadata(path).num_rows != entry.get("record_count"):
            raise KnowledgeBuildError(
                f"Gold export count differs from the manifest for {dataset_name}."
            )
        if report.get("output_record_counts", {}).get(dataset_name) != entry.get(
            "record_count"
        ):
            raise KnowledgeBuildError(
                f"Successful run count differs from the manifest for {dataset_name}."
            )
    return manifest, report


def _reference_content(
    *,
    source_table: str,
    fingerprint: str,
    generated_at: str,
    run_id: str,
    body: str,
) -> str:
    return (
        f"# Validated Gold reference: {source_table}\n\n"
        f"Source table: {source_table}\n"
        f"Snapshot fingerprint: sha256:{fingerprint}\n"
        f"Generated at UTC: {generated_at}\n"
        f"Source pipeline run ID: {run_id}\n\n"
        f"{body.strip()}\n"
    )


def _write_if_snapshot_changed(path: Path, content: str, fingerprint: str) -> bool:
    marker = f"Snapshot fingerprint: sha256:{fingerprint}"
    if path.is_file() and marker in path.read_text(encoding="utf-8"):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return True


def build_analytical_references(
    config: RAGConfig | None = None,
) -> dict[str, Any]:
    """Create/update references using only manifest-verified Gold Parquet."""
    settings = config or RAGConfig()
    manifest, report = _verified_gold(settings)
    generated_at = datetime.now(UTC).isoformat()
    run_id = manifest["pipeline_run_id"]
    generated_dir = settings.knowledge_base_dir / "generated"
    generated_dir.mkdir(parents=True, exist_ok=True)

    summary_path = settings.gold_dir / "mart_revenue_summary.parquet"
    summary_fingerprint = _sha256_file(summary_path)
    summary = parquet.read_table(summary_path).to_pylist()
    if len(summary) != 1:
        raise KnowledgeBuildError("Gold revenue summary must contain exactly one row.")
    summary_row = summary[0]
    totals = {
        "gross_revenue": f"{summary_row['gross_revenue_transaction_date']:.2f}",
        "refunds": f"{summary_row['total_refunds_return_date']:.2f}",
        "net_revenue": f"{summary_row['net_revenue_lifetime']:.2f}",
    }
    if totals != BASELINE_TOTALS or totals != manifest.get("financial_totals"):
        raise KnowledgeBuildError(
            "Gold revenue summary does not match verified baseline and manifest totals."
        )
    financial_text = (
        "This reference is generated from the validated one-row "
        "`mart_revenue_summary` Gold table. Values are read from that Parquet "
        "snapshot; they are synthetic demonstration data.\n\n"
        f"- Sales transactions: {summary_row['sale_count']}\n"
        f"- Return events: {summary_row['return_count']}\n"
        f"- Gross revenue on transaction dates: {totals['gross_revenue']}\n"
        f"- Refunds on return event dates: {totals['refunds']}\n"
        f"- Lifetime net revenue: {totals['net_revenue']}\n\n"
        "Lifetime net revenue is gross revenue less refunds over the full "
        "source window; it is not a monthly allocation."
    )
    financial_path = generated_dir / "gold_financial_summary.md"
    financial_written = _write_if_snapshot_changed(
        financial_path,
        _reference_content(
            source_table="mart_revenue_summary",
            fingerprint=summary_fingerprint,
            generated_at=generated_at,
            run_id=run_id,
            body=financial_text,
        ),
        summary_fingerprint,
    )

    regional_path = settings.gold_dir / "mart_regional_sales.parquet"
    regional_fingerprint = _sha256_file(regional_path)
    regional_rows = parquet.read_table(regional_path).to_pylist()
    if len(regional_rows) != manifest["datasets"]["mart_regional_sales"]["record_count"]:
        raise KnowledgeBuildError("Gold regional export row count differs from manifest.")
    regional_rows.sort(key=lambda row: row["region"])
    regional_lines = [
        (
            "This reference is generated from the validated `mart_regional_sales` "
            "Gold table. Amounts and quantities are read from the recorded Parquet "
            "snapshot and represent synthetic demonstration data."
        ),
        "",
        (
            "| Region | Gross revenue (transaction date) | Refunds (return date) | "
            "Units sold | Units returned |"
        ),
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in regional_rows:
        regional_lines.append(
            f"| {row['region']} | "
            f"{row['gross_revenue_transaction_date']:.2f} | "
            f"{row['total_refunds_return_date']:.2f} | "
            f"{row['total_sales_quantity']} | "
            f"{row['total_returned_quantity']} |"
        )
    regional_text = "\n".join(regional_lines)
    regional_file = generated_dir / "gold_regional_summary.md"
    regional_written = _write_if_snapshot_changed(
        regional_file,
        _reference_content(
            source_table="mart_regional_sales",
            fingerprint=regional_fingerprint,
            generated_at=generated_at,
            run_id=run_id,
            body=regional_text,
        ),
        regional_fingerprint,
    )
    return {
        "pipeline_run_id": run_id,
        "generated_documents": [
            financial_path.relative_to(settings.project_root).as_posix(),
            regional_file.relative_to(settings.project_root).as_posix(),
        ],
        "updated_documents": sum((financial_written, regional_written)),
        "source_record_counts": {
            "mart_revenue_summary": manifest["datasets"]["mart_revenue_summary"][
                "record_count"
            ],
            "mart_regional_sales": manifest["datasets"]["mart_regional_sales"][
                "record_count"
            ],
        },
        "financial_totals": totals,
        "successful_pipeline_status": report["overall_pipeline_status"],
    }
