"""Validate mounted project data, initialize the Linux Chroma index, and start UI."""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag.config import RAGConfig
from ai_assistant.rag.vector_store import LocalVectorStore
from scripts.container_support import verify_analytical_data


def _ensure_writable_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=".retailiq-write-check-",
        dir=path,
        delete=True,
    ):
        pass


def initialize_runtime() -> dict[str, object]:
    data_report = verify_analytical_data(ROOT)
    knowledge_dir = ROOT / "data" / "knowledge_base"
    documents = sorted(knowledge_dir.glob("*.md"))
    if not documents:
        raise RuntimeError(f"No Markdown knowledge documents found in {knowledge_dir}.")

    log_path = Path(
        os.environ.get(
            "RETAILIQ_MONITOR_LOG",
            str(ROOT / "data" / "monitoring" / "assistant_requests.jsonl"),
        )
    )
    if not log_path.is_absolute():
        log_path = ROOT / log_path
    _ensure_writable_directory(log_path.parent)

    config = RAGConfig(project_root=ROOT)
    store = LocalVectorStore(config)
    _ensure_writable_directory(config.vector_db_dir)
    ingestion = store.ingest(knowledge_dir)
    if ingestion.collection_count < 1:
        raise RuntimeError("The persistent Chroma collection is empty after ingestion.")

    return {
        "status": "initialized",
        "gold_dataset_count": data_report["gold_dataset_count"],
        "knowledge_document_count": len(documents),
        "vector_collection": ingestion.collection_name,
        "vector_chunk_count": ingestion.collection_count,
        "chunks_added": ingestion.chunks_added,
        "chunks_updated": ingestion.chunks_updated,
        "chunks_removed": ingestion.chunks_removed,
        "monitoring_log": str(log_path),
        "financial_totals": data_report["financial_totals"],
    }


def main() -> None:
    report = initialize_runtime()
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "apps/retailiq_monitor.py",
            "--server.address=0.0.0.0",
            "--server.port=8501",
            "--server.headless=true",
        ],
    )


if __name__ == "__main__":
    main()