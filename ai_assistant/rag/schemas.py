"""Validated API and evidence schemas for RAG responses."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["document", "sql"]
    source_id: str
    source_document: str
    section: str
    chunk_id: str | None = None


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    source_document_id: str
    source_document: str
    section: str
    content: str
    distance_score: float = Field(ge=0, le=2)
    document_type: str
    snapshot_version: str


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int | None = Field(default=None, ge=0)
    candidate_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class StageTiming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latency_ms: float | None = Field(default=None, ge=0)
    status: Literal["success", "failed", "skipped"]


class RAGResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    question: str
    answer: str
    answer_mode: Literal["offline", "llm"]
    route: Literal["knowledge", "nlqa", "unsupported", "blocked"]
    citations: list[Citation]
    retrieved_chunks: list[RetrievedChunk]
    latency_ms: float = Field(ge=0)
    retrieval_latency_ms: float | None = Field(default=None, ge=0)
    model: str | None = None
    token_usage: TokenUsage | None = None
    stage_timings: dict[str, StageTiming] = Field(default_factory=dict)
    retry_count: int = Field(default=0, ge=0)
    status: Literal["answered", "abstained", "blocked", "failed"]
    error: str | None = None


class GeneratedAnswer(BaseModel):
    """Gemini may return an answer and cited retrieved chunk IDs, never SQL."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    citations: list[str]
    abstained: bool = False
