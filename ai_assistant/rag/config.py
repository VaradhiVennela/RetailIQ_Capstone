"""Project-relative configuration for the local RetailIQ RAG assistant."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COLLECTION_NAME = "retailiq_knowledge"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"


@dataclass(frozen=True)
class RAGConfig:
    project_root: Path = ROOT
    top_k: int = 3
    max_distance: float = 0.65
    max_chunk_tokens: int = 180

    def __post_init__(self) -> None:
        if self.top_k < 1:
            raise ValueError("top_k must be a positive integer.")
        if not 0 <= self.max_distance <= 2:
            raise ValueError("Cosine distance must be between 0 and 2.")
        if not 1 <= self.max_chunk_tokens <= 256:
            raise ValueError("max_chunk_tokens must be between 1 and 256.")

    @property
    def knowledge_base_dir(self) -> Path:
        return self.project_root / "data" / "knowledge_base"

    @property
    def vector_db_dir(self) -> Path:
        return self.project_root / "data" / "vector_db" / "chroma"

    @property
    def warehouse_path(self) -> Path:
        return self.project_root / "data" / "warehouse" / "retailiq.duckdb"

    @property
    def gold_dir(self) -> Path:
        return self.project_root / "data" / "gold"

    @property
    def evidence_dir(self) -> Path:
        return self.project_root / "evidence" / "12_rag_pipeline"
