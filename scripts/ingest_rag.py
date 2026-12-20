"""Refresh Gold references and idempotently ingest Markdown into ChromaDB."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag.config import RAGConfig
from ai_assistant.rag.knowledge_builder import build_analytical_references
from ai_assistant.rag.vector_store import LocalVectorStore


def main() -> int:
    config = RAGConfig()
    references = build_analytical_references(config)
    store = LocalVectorStore(config)
    ingestion = store.ingest()
    result = {
        "reference_generation": references,
        "vector_ingestion": ingestion.__dict__,
    }
    config.evidence_dir.mkdir(parents=True, exist_ok=True)
    report_path = config.evidence_dir / "knowledge_base_ingestion.json"
    report_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
