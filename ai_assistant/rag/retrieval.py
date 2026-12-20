"""Cosine-distance retrieval with validated metadata filters."""

import time
from dataclasses import dataclass
from typing import Any

from ai_assistant.rag.config import RAGConfig
from ai_assistant.rag.schemas import RetrievedChunk
from ai_assistant.rag.vector_store import LocalVectorStore

_FILTERABLE_FIELDS = {
    "source_document_id",
    "source_filename",
    "document_type",
    "snapshot_version",
}


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    latency_ms: float


class Retriever:
    def __init__(self, store: LocalVectorStore, config: RAGConfig) -> None:
        self.store = store
        self.config = config

    def retrieve(
        self,
        question: str,
        *,
        top_k: int | None = None,
        metadata_filter: dict[str, str] | None = None,
    ) -> RetrievalResult:
        normalized = question.strip()
        if not normalized:
            raise ValueError("Retrieval question must not be empty.")
        limit = top_k if top_k is not None else self.config.top_k
        if not 1 <= limit <= 100:
            raise ValueError("top_k must be between 1 and 100.")
        where: dict[str, Any] | None = None
        if metadata_filter is not None:
            if not metadata_filter or set(metadata_filter) - _FILTERABLE_FIELDS:
                raise ValueError("Unsupported or empty metadata filter.")
            if any(not isinstance(value, str) or not value for value in metadata_filter.values()):
                raise ValueError("Metadata filter values must be non-empty strings.")
            where = metadata_filter

        if self.store.collection.count() == 0:
            return RetrievalResult(chunks=[], latency_ms=0.0)
        started = time.perf_counter()
        results = self.store.collection.query(
            query_texts=[normalized],
            n_results=min(limit, self.store.collection.count()),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 3)
        ids = results["ids"][0]
        documents = results["documents"][0]
        metadata_rows = results["metadatas"][0]
        distances = results["distances"][0]
        chunks = [
            RetrievedChunk(
                chunk_id=chunk_id,
                source_document_id=metadata["source_document_id"],
                source_document=metadata["source_filename"],
                section=metadata["section"],
                content=content,
                distance_score=float(distance),
                document_type=metadata["document_type"],
                snapshot_version=metadata["snapshot_version"],
            )
            for chunk_id, content, metadata, distance in zip(
                ids, documents, metadata_rows, distances, strict=True
            )
        ]
        return RetrievalResult(chunks=chunks, latency_ms=latency_ms)
