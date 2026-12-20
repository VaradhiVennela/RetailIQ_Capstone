"""Observability adapter for the existing RAG assistant interface."""

import time
from typing import Literal

from ai_assistant.nlqa.assistant import BusinessQA, QAResult
from ai_assistant.rag.assistant import RAGAssistant
from ai_assistant.rag.schemas import RAGResponse
from monitoring.observability import OperationalLogger, TraceRecorder


class ObservedRAGAssistant:
    """Run the existing assistant and persist sanitized request telemetry."""

    def __init__(
        self,
        assistant: RAGAssistant,
        logger: OperationalLogger,
        *,
        traffic_type: Literal[
            "development_test", "offline", "mocked", "live"
        ] | None = None,
    ) -> None:
        self.assistant = assistant
        self.logger = logger
        self.traffic_type = traffic_type

    def answer(
        self,
        question: str,
        *,
        mode: Literal["offline", "llm"] = "offline",
        top_k: int | None = None,
        metadata_filter: dict[str, str] | None = None,
    ) -> RAGResponse:
        trace = TraceRecorder()
        started = time.perf_counter()
        try:
            response = self.assistant.answer(
                question,
                mode=mode,
                top_k=top_k,
                metadata_filter=metadata_filter,
                trace=trace,
            )
        except Exception as error:
            self.logger.log_failure(
                trace=trace,
                error=error,
                total_latency_ms=(time.perf_counter() - started) * 1000,
                requested_mode=mode,
                traffic_type=self.traffic_type or "offline",
            )
            raise
        self.logger.log_response(
            trace=trace,
            response=response,
            total_latency_ms=(time.perf_counter() - started) * 1000,
            requested_mode=mode,
            traffic_type=self.traffic_type,
        )
        return response


class ObservedBusinessQA:
    """Run the existing Gemini-to-approved-SQL NLQA and persist telemetry."""

    def __init__(
        self,
        assistant: BusinessQA,
        logger: OperationalLogger,
        *,
        traffic_type: Literal[
            "development_test", "offline", "mocked", "live"
        ] | None = None,
    ) -> None:
        self.assistant = assistant
        self.logger = logger
        self.traffic_type = traffic_type

    def answer(self, question: str) -> QAResult:
        trace = TraceRecorder()
        started = time.perf_counter()
        try:
            result = self.assistant.answer(question, trace=trace)
        except Exception as error:
            self.logger.log_failure(
                trace=trace,
                error=error,
                total_latency_ms=(time.perf_counter() - started) * 1000,
                requested_mode="llm",
                traffic_type=self.traffic_type or "offline",
            )
            raise
        self.logger.log_nlqa_result(
            trace=trace,
            result=result,
            total_latency_ms=(time.perf_counter() - started) * 1000,
            traffic_type=self.traffic_type,
        )
        return result
