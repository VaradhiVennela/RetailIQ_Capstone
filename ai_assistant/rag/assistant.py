"""Grounded knowledge answers and deterministic routing to approved NLQA SQL."""

import time
from typing import Literal

from ai_assistant.nlqa.assistant import format_answer
from ai_assistant.nlqa.errors import (
    LLMConfigurationError,
    LLMRequestError,
    NLQAError,
)
from ai_assistant.nlqa.query_catalog import validate_selection
from ai_assistant.nlqa.query_executor import execute_template
from ai_assistant.rag.config import RAGConfig
from ai_assistant.rag.llm_client import GeminiAnswerGenerator
from ai_assistant.rag.query_router import route_question
from ai_assistant.rag.retrieval import Retriever
from ai_assistant.rag.schemas import (
    Citation,
    GeneratedAnswer,
    RAGResponse,
    RetrievedChunk,
    StageTiming,
    TokenUsage,
)
from ai_assistant.rag.security import (
    CitationValidationError,
    UnsafeGeneratedAnswerError,
    unsafe_generated_answer_reason,
    unsafe_request_reason,
    validate_citations,
)
from ai_assistant.rag.vector_store import LocalVectorStore
from monitoring.observability import TraceRecorder


class RAGAssistant:
    """Local RAG assistant with optional grounded Gemini prose generation."""

    def __init__(
        self,
        *,
        config: RAGConfig | None = None,
        store: LocalVectorStore | None = None,
        generator: GeminiAnswerGenerator | None = None,
    ) -> None:
        self.config = config or RAGConfig()
        self.store = store or LocalVectorStore(self.config)
        self.retriever = Retriever(self.store, self.config)
        self.generator = generator

    def answer(
        self,
        question: str,
        *,
        mode: Literal["offline", "llm"] = "offline",
        top_k: int | None = None,
        metadata_filter: dict[str, str] | None = None,
        trace: TraceRecorder | None = None,
    ) -> RAGResponse:
        trace = trace or TraceRecorder()
        trace.requested_mode = mode
        started = time.perf_counter()
        trace_id = trace.trace_id
        with trace.stage("input_validation"):
            normalized_question = question.strip()
            if not normalized_question:
                raise ValueError("Question must not be empty.")
            if mode not in ("offline", "llm"):
                raise ValueError("Answer mode must be 'offline' or 'llm'.")

        with trace.stage("security_checks"):
            unsafe_reason = unsafe_request_reason(normalized_question)
        if unsafe_reason:
            return self._response(
                trace_id=trace_id,
                question=normalized_question,
                answer=unsafe_reason,
                answer_mode="offline",
                route="blocked",
                status="blocked",
                started=started,
                trace=trace,
            )

        with trace.stage("query_routing"):
            decision = route_question(normalized_question)
        trace.request_route = (
            "sql" if decision.route == "nlqa"
            else "rag" if decision.route == "knowledge"
            else decision.route
        )
        if decision.route == "nlqa":
            return self._answer_sql(
                trace_id=trace_id,
                question=normalized_question,
                query_id=decision.query_id,
                parameters=decision.parameters or {},
                started=started,
                trace=trace,
            )
        if decision.route == "unsupported":
            return self._response(
                trace_id=trace_id,
                question=normalized_question,
                answer=(
                    "Unavailable: this analytical question has no approved "
                    "deterministic query mapping."
                ),
                answer_mode="offline",
                route="unsupported",
                status="abstained",
                started=started,
                error=decision.reason,
                trace=trace,
            )

        with trace.stage("document_retrieval"):
            retrieval = self.retriever.retrieve(
                normalized_question,
                top_k=top_k,
                metadata_filter=metadata_filter,
            )
        chunks = retrieval.chunks
        evidence = [
            chunk
            for chunk in chunks
            if chunk.distance_score <= self.config.max_distance
        ]
        if not evidence:
            return self._response(
                trace_id=trace_id,
                question=normalized_question,
                answer="I could not find sufficient evidence in the local knowledge base.",
                answer_mode="offline",
                route="knowledge",
                status="abstained",
                started=started,
                retrieved_chunks=chunks,
                retrieval_latency_ms=retrieval.latency_ms,
                trace=trace,
            )

        if mode == "llm":
            return self._answer_with_llm(
                trace_id=trace_id,
                question=normalized_question,
                evidence=evidence,
                retrieved_chunks=chunks,
                started=started,
                retrieval_latency_ms=retrieval.latency_ms,
                trace=trace,
            )
        return self._answer_offline(
            trace_id=trace_id,
            question=normalized_question,
            evidence=evidence,
            retrieved_chunks=chunks,
            started=started,
            retrieval_latency_ms=retrieval.latency_ms,
            trace=trace,
        )

    def _answer_sql(
        self,
        *,
        trace_id: str,
        question: str,
        query_id: str | None,
        parameters: dict[str, str],
        started: float,
        trace: TraceRecorder,
    ) -> RAGResponse:
        if query_id is None:
            return self._response(
                trace_id=trace_id,
                question=question,
                answer="Unavailable: no approved analytical query was selected.",
                answer_mode="offline",
                route="unsupported",
                status="failed",
                started=started,
                trace=trace,
            )
        try:
            with trace.stage("security_checks"):
                validate_selection(query_id, parameters)
            with trace.stage("sql_execution"):
                execution = execute_template(
                    query_id,
                    parameters,
                    database_path=self.config.warehouse_path,
                )
        except NLQAError as error:
            return self._response(
                trace_id=trace_id,
                question=question,
                answer="The approved analytical query could not be completed.",
                answer_mode="offline",
                route="nlqa",
                status="failed",
                started=started,
                error=str(error),
                trace=trace,
            )
        citation = Citation(
            source_type="sql",
            source_id=execution.query_id,
            source_document=execution.query_id,
            section="Validated DuckDB Gold query",
        )
        validate_citations(
            [citation],
            [],
            executed_source_ids={execution.query_id},
        )
        return self._response(
            trace_id=trace_id,
            question=question,
            answer=format_answer(execution.rows),
            answer_mode="offline",
            route="nlqa",
            status="answered",
            started=started,
            citations=[citation],
            trace=trace,
        )

    def _answer_offline(
        self,
        *,
        trace_id: str,
        question: str,
        evidence: list[RetrievedChunk],
        retrieved_chunks: list[RetrievedChunk],
        started: float,
        error: str | None = None,
        retrieval_latency_ms: float | None = None,
        trace: TraceRecorder,
    ) -> RAGResponse:
        citations = [
            Citation(
                source_type="document",
                source_id=chunk.source_document_id,
                source_document=chunk.source_document,
                section=chunk.section,
                chunk_id=chunk.chunk_id,
            )
            for chunk in evidence
        ]
        validate_citations(citations, retrieved_chunks)
        excerpts = [
            f"[{chunk.source_document} - {chunk.section}]\n{chunk.content}"
            for chunk in evidence
        ]
        return self._response(
            trace_id=trace_id,
            question=question,
            answer="\n\n".join(excerpts),
            answer_mode="offline",
            route="knowledge",
            status="answered",
            started=started,
            citations=citations,
            retrieved_chunks=retrieved_chunks,
            error=error,
            retrieval_latency_ms=retrieval_latency_ms,
            trace=trace,
        )

    def _answer_with_llm(
        self,
        *,
        trace_id: str,
        question: str,
        evidence: list[RetrievedChunk],
        retrieved_chunks: list[RetrievedChunk],
        started: float,
        retrieval_latency_ms: float,
        trace: TraceRecorder,
    ) -> RAGResponse:
        try:
            generator = self.generator or GeminiAnswerGenerator(
                project_root=self.config.project_root
            )
            with trace.stage("llm_generation"):
                if isinstance(generator, GeminiAnswerGenerator):
                    generated, raw_usage, model = generator.generate(
                        question,
                        evidence,
                        on_request=trace.mark_live_request,
                    )
                else:
                    generated, raw_usage, model = generator.generate(
                        question, evidence
                    )
            unsafe_answer = unsafe_generated_answer_reason(generated.answer)
            if unsafe_answer:
                raise UnsafeGeneratedAnswerError(unsafe_answer)
            citations = self._generated_citations(generated, evidence)
            validate_citations(citations, retrieved_chunks)
            if generated.abstained:
                return self._response(
                    trace_id=trace_id,
                    question=question,
                    answer=generated.answer
                    or "The available evidence is insufficient to answer.",
                    answer_mode="llm",
                    route="knowledge",
                    status="abstained",
                    started=started,
                    citations=citations,
                    retrieved_chunks=retrieved_chunks,
                    model=model,
                    token_usage=TokenUsage.model_validate(raw_usage),
                    retrieval_latency_ms=retrieval_latency_ms,
                    trace=trace,
                )
            if not generated.answer.strip() or not citations:
                raise CitationValidationError(
                    "A generated answer must include text and at least one valid citation."
                )
            return self._response(
                trace_id=trace_id,
                question=question,
                answer=generated.answer.strip(),
                answer_mode="llm",
                route="knowledge",
                status="answered",
                started=started,
                citations=citations,
                retrieved_chunks=retrieved_chunks,
                model=model,
                token_usage=TokenUsage.model_validate(raw_usage),
                retrieval_latency_ms=retrieval_latency_ms,
                trace=trace,
            )
        except (
            LLMConfigurationError,
            LLMRequestError,
            CitationValidationError,
            UnsafeGeneratedAnswerError,
        ) as error:
            return self._answer_offline(
                trace_id=trace_id,
                question=question,
                evidence=evidence,
                retrieved_chunks=retrieved_chunks,
                started=started,
                error=(
                    f"LLM answer unavailable; returned local evidence excerpts instead: "
                    f"{error}"
                ),
                retrieval_latency_ms=retrieval_latency_ms,
                trace=trace,
            )

    @staticmethod
    def _generated_citations(
        generated: GeneratedAnswer,
        evidence: list[RetrievedChunk],
    ) -> list[Citation]:
        chunks_by_id = {chunk.chunk_id: chunk for chunk in evidence}
        citations: list[Citation] = []
        for chunk_id in generated.citations:
            chunk = chunks_by_id.get(chunk_id)
            if chunk is None:
                raise CitationValidationError(
                    "Gemini returned a citation not present in retrieved evidence."
                )
            citations.append(
                Citation(
                    source_type="document",
                    source_id=chunk.source_document_id,
                    source_document=chunk.source_document,
                    section=chunk.section,
                    chunk_id=chunk.chunk_id,
                )
            )
        return citations

    @staticmethod
    def _response(
        *,
        trace_id: str,
        question: str,
        answer: str,
        answer_mode: Literal["offline", "llm"],
        route: Literal["knowledge", "nlqa", "unsupported", "blocked"],
        status: Literal["answered", "abstained", "blocked", "failed"],
        started: float,
        citations: list[Citation] | None = None,
        retrieved_chunks: list[RetrievedChunk] | None = None,
        model: str | None = None,
        token_usage: TokenUsage | None = None,
        error: str | None = None,
        retrieval_latency_ms: float | None = None,
        trace: TraceRecorder,
    ) -> RAGResponse:
        validation_started = time.perf_counter()
        try:
            response = RAGResponse.model_validate(
                {
                    "trace_id": trace_id,
                    "question": question,
                    "answer": answer,
                    "answer_mode": answer_mode,
                    "route": route,
                    "citations": citations or [],
                    "retrieved_chunks": retrieved_chunks or [],
                    "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                    "retrieval_latency_ms": retrieval_latency_ms,
                    "model": model,
                    "token_usage": token_usage,
                    "retry_count": trace.retry_count,
                    "status": status,
                    "error": error,
                }
            )
        except Exception:
            trace.set_stage(
                "response_validation",
                latency_ms=(time.perf_counter() - validation_started) * 1000,
                status="failed",
            )
            raise
        trace.set_stage(
            "response_validation",
            latency_ms=(time.perf_counter() - validation_started) * 1000,
            status="success",
        )
        response.stage_timings = {
            name: StageTiming.model_validate(value)
            for name, value in trace.snapshot().items()
        }
        return response

