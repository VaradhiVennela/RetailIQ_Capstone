"""Persistent Chroma collection and deterministic idempotent synchronization."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb

from ai_assistant.rag.config import COLLECTION_NAME, RAGConfig
from ai_assistant.rag.documents import chunk_document, load_documents
from ai_assistant.rag.embeddings import create_embedding_function


@dataclass(frozen=True)
class IngestionSummary:
    collection_name: str
    documents_seen: int
    chunks_seen: int
    chunks_added: int
    chunks_updated: int
    chunks_unchanged: int
    chunks_removed: int
    collection_count: int


class LocalVectorStore:
    """Local persistent Chroma store using cosine distance."""

    def __init__(
        self,
        config: RAGConfig,
        *,
        embedding_function: Any | None = None,
    ) -> None:
        self.config = config
        self.config.vector_db_dir.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(config.vector_db_dir))
        self.embedding_function = (
            embedding_function or create_embedding_function()
        )
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
            embedding_function=self.embedding_function,
        )
        if self.collection.metadata.get("hnsw:space") != "cosine":
            raise ValueError(
                f"Collection {COLLECTION_NAME!r} must use cosine distance."
            )

    def ingest(self, knowledge_base_dir: Path | None = None) -> IngestionSummary:
        """Upsert changed chunks and remove stale or deleted document chunks."""
        source_dir = knowledge_base_dir or self.config.knowledge_base_dir
        documents = load_documents(source_dir)
        tokenizer = getattr(self.embedding_function, "tokenizer", None)
        token_counter = (
            (lambda content: sum(tokenizer.encode(content).attention_mask))
            if tokenizer is not None
            else None
        )
        chunks = [
            chunk
            for document in documents
            for chunk in chunk_document(
                document,
                max_tokens=self.config.max_chunk_tokens,
                token_counter=token_counter,
            )
        ]
        if not chunks:
            raise ValueError("Knowledge base contains no non-empty Markdown sections.")

        current = self.collection.get(include=["metadatas"])
        existing_ids = set(current["ids"])
        existing_metadata = dict(
            zip(current["ids"], current["metadatas"], strict=True)
        )
        existing_sources = {
            metadata["source_document_id"] for metadata in existing_metadata.values()
        }
        expected_ids = {chunk.chunk_id for chunk in chunks}
        changed_chunks = [
            chunk
            for chunk in chunks
            if chunk.chunk_id not in existing_ids
            or existing_metadata[chunk.chunk_id].get("content_hash")
            != chunk.metadata["content_hash"]
        ]
        unchanged_count = len(chunks) - len(changed_chunks)

        if changed_chunks:
            self.collection.upsert(
                ids=[chunk.chunk_id for chunk in changed_chunks],
                documents=[chunk.content for chunk in changed_chunks],
                metadatas=[chunk.metadata for chunk in changed_chunks],
            )

        stale_ids = sorted(existing_ids - expected_ids)
        if stale_ids:
            self.collection.delete(ids=stale_ids)
        added_count = sum(
            chunk.metadata["source_document_id"] not in existing_sources
            for chunk in changed_chunks
        )
        updated_count = len(changed_chunks) - added_count
        return IngestionSummary(
            collection_name=COLLECTION_NAME,
            documents_seen=len(documents),
            chunks_seen=len(chunks),
            chunks_added=added_count,
            chunks_updated=updated_count,
            chunks_unchanged=unchanged_count,
            chunks_removed=len(stale_ids),
            collection_count=self.collection.count(),
        )

