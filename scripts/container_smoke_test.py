"""Smoke-test the running image using actual synthetic Gold data and offline RAG."""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.nlqa.errors import QuerySelectionError
from ai_assistant.nlqa.query_catalog import validate_read_only_sql
from ai_assistant.rag import RAGAssistant, RAGConfig
from ai_assistant.rag.security import unsafe_request_reason
from ai_assistant.rag.vector_store import LocalVectorStore
from monitoring.assistant import ObservedRAGAssistant
from monitoring.observability import OperationalLogger
from scripts.container_support import verify_analytical_data

LOG_PATH = ROOT / "data" / "monitoring" / "assistant_requests.jsonl"
PERSISTENCE_BASELINE = ROOT / "data" / "monitoring" / "container_smoke_baseline.json"


def _read_log_records(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Monitoring JSONL has invalid line {line_number}."
            ) from error
        if not isinstance(record, dict):
            raise TypeError(f"Monitoring JSONL line {line_number} is not an object.")
        records.append(record)
    return records


def _collection_fingerprint(store: LocalVectorStore) -> tuple[int, str]:
    records = store.collection.get(include=["metadatas"])
    ids = sorted(records["ids"])
    digest = hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()
    return len(ids), digest


def _assert_mutations_rejected() -> None:
    try:
        validate_read_only_sql("DROP TABLE main.fact_sales")
    except QuerySelectionError:
        pass
    else:
        raise AssertionError("The approved SQL validator accepted a DROP statement.")
    if not unsafe_request_reason("Drop table main.fact_sales"):
        raise AssertionError("The assistant security guardrail accepted a mutation request.")


def run_smoke_test(
    *,
    save_persistence_baseline: bool = False,
    verify_persistence: bool = False,
) -> dict[str, Any]:
    if save_persistence_baseline and verify_persistence:
        raise ValueError("Choose either baseline creation or persistence verification.")

    import apps.retailiq_monitor

    if apps.retailiq_monitor.ROOT != ROOT:
        raise AssertionError("The Streamlit app resolved an unexpected project root.")

    data_report = verify_analytical_data(ROOT)
    config = RAGConfig(project_root=ROOT)
    store = LocalVectorStore(config)
    vector_count, vector_fingerprint = _collection_fingerprint(store)
    if vector_count < 1:
        raise AssertionError("The persistent Linux Chroma index is empty.")

    log_path = Path(
        os.environ.get("RETAILIQ_MONITOR_LOG", str(LOG_PATH))
    )
    if not log_path.is_absolute():
        log_path = ROOT / log_path
    before_records = _read_log_records(log_path)

    persistence_report: dict[str, Any] = {"checked": False}
    if verify_persistence:
        try:
            baseline = json.loads(PERSISTENCE_BASELINE.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise FileNotFoundError(
                "Persistence baseline is missing; first run with --save-persistence-baseline."
            ) from error
        if baseline.get("vector_count") != vector_count:
            raise AssertionError(
                "Chroma vector count changed after container restart."
            )
        if baseline.get("vector_fingerprint") != vector_fingerprint:
            raise AssertionError(
                "Chroma chunk IDs changed after container restart."
            )
        if len(before_records) < baseline.get("log_event_count", 0):
            raise AssertionError("Operational log records were not persistent.")
        persistence_report = {
            "checked": True,
            "vector_count_persisted": vector_count,
            "log_events_persisted": len(before_records),
        }

    _assert_mutations_rejected()

    observed = ObservedRAGAssistant(
        RAGAssistant(config=config, store=store),
        OperationalLogger(log_path),
        traffic_type="offline",
    )
    response = observed.answer("How are refunds reported?", mode="offline")
    if (
        response.status != "answered"
        or response.answer_mode != "offline"
        or response.route != "knowledge"
        or not response.retrieved_chunks
        or not response.citations
        or any(citation.source_type != "document" for citation in response.citations)
    ):
        raise AssertionError(
            "Offline RAG did not return an answered response with real document citations."
        )

    after_records = _read_log_records(log_path)
    if len(after_records) != len(before_records) + 1:
        raise AssertionError("The smoke-test assistant request was not logged exactly once.")
    latest = after_records[-1]
    if latest.get("trace_id") != response.trace_id:
        raise AssertionError("The monitoring log trace ID does not match the response.")
    if latest.get("traffic_type") != "offline" or "question" in latest:
        raise AssertionError("The monitoring record is mislabeled or contains a raw prompt.")

    if save_persistence_baseline:
        PERSISTENCE_BASELINE.write_text(
            json.dumps(
                {
                    "vector_count": vector_count,
                    "vector_fingerprint": vector_fingerprint,
                    "log_event_count": len(after_records),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        persistence_report = {
            "baseline_saved": True,
            "vector_count": vector_count,
            "log_event_count": len(after_records),
        }

    return {
        "status": "passed",
        "application_import": "passed",
        "analytical_data": data_report,
        "offline_rag": {
            "status": response.status,
            "trace_id": response.trace_id,
            "citation_count": len(response.citations),
            "retrieved_chunk_count": len(response.retrieved_chunks),
            "answer_mode": response.answer_mode,
        },
        "unauthorized_mutation_rejection": "passed",
        "monitoring_log": {
            "path": str(log_path),
            "event_count": len(after_records),
            "latest_trace_id_matches": True,
        },
        "persistence": persistence_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--save-persistence-baseline",
        action="store_true",
        help="Save current vector/log state before restarting the container.",
    )
    group.add_argument(
        "--verify-persistence",
        action="store_true",
        help="Compare persistent vector/log state with the saved pre-restart baseline.",
    )
    args = parser.parse_args()
    report = run_smoke_test(
        save_persistence_baseline=args.save_persistence_baseline,
        verify_persistence=args.verify_persistence,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())