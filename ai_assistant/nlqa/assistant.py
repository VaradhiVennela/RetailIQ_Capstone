"""Business Q&A orchestration over Gemini selection and DuckDB templates."""

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from dataclasses import field as dataclass_field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Protocol

from ai_assistant.nlqa.errors import (
    DailyQuotaExceededError,
    LLMRequestError,
    NLQAError,
    UnsupportedQuestionError,
)
from ai_assistant.nlqa.llm_client import GeminiQuerySelector, QuerySelection
from ai_assistant.nlqa.query_catalog import validate_selection
from ai_assistant.nlqa.query_executor import QueryExecution, execute_selection
from ai_assistant.nlqa.schema_metadata import (
    ROOT,
    MetadataVariant,
    load_metadata,
)
from monitoring.observability import TraceRecorder


class QuerySelector(Protocol):
    def select(
        self,
        question: str,
        metadata: dict[str, Any],
        *,
        before_request: Callable[[int], None] | None = None,
        after_request_error: Callable[[int, Exception, float], None] | None = None,
    ) -> Any: ...


@dataclass(frozen=True)
class QAResult:
    question: str
    metadata_variant: str
    selected_query_id: str | None
    parameters: dict[str, str]
    actual_answer: list[dict[str, Any]] | None
    answer_text: str | None
    sql_template: str | None
    sql_parameters: tuple[str, ...]
    latency_ms: float
    token_usage: dict[str, int | None]
    model: str | None
    unsupported: bool
    error: str | None
    api_failure: bool = False
    trace_id: str = ""
    stage_timings: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    retry_count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class BusinessQA:
    """Answer supported questions with fixed SQL and deterministic results."""

    def __init__(
        self,
        *,
        metadata_variant: MetadataVariant = "enhanced",
        project_root: Path = ROOT,
        selector: QuerySelector | None = None,
    ) -> None:
        self.project_root = project_root.resolve()
        self.database_path = (
            self.project_root / "data" / "warehouse" / "retailiq.duckdb"
        )
        self.metadata_variant = metadata_variant
        self.metadata = load_metadata(
            metadata_variant, database_path=self.database_path
        )
        self.selector = selector or GeminiQuerySelector(
            project_root=self.project_root
        )

    def answer(
        self,
        question: str,
        *,
        before_request: Callable[[int], None] | None = None,
        after_request_error: Callable[[int, Exception, float], None] | None = None,
        trace: TraceRecorder | None = None,
    ) -> QAResult:
        trace = trace or TraceRecorder()
        trace.requested_mode = "llm"
        trace.request_route = "sql"
        with trace.stage("input_validation"):
            normalized_question = question.strip()
            if not normalized_question:
                raise ValueError("Question must not be empty.")
        started = time.perf_counter()
        selection_id: str | None = None
        selection_parameters: dict[str, str] = {}
        token_usage: dict[str, int | None] = {
            "prompt_tokens": None,
            "candidate_tokens": None,
            "total_tokens": None,
        }
        model: str | None = None
        try:
            def on_request(attempt: int) -> None:
                trace.retry_count = max(trace.retry_count, attempt - 1)
                if isinstance(self.selector, GeminiQuerySelector):
                    trace.mark_live_request()
                if before_request is not None:
                    before_request(attempt)

            with trace.stage("llm_generation"):
                if (
                    isinstance(self.selector, GeminiQuerySelector)
                    or before_request is not None
                    or after_request_error is not None
                ):
                    selected = self.selector.select(
                        normalized_question,
                        self.metadata,
                        before_request=on_request,
                        after_request_error=after_request_error,
                    )
                else:
                    selected = self.selector.select(
                        normalized_question, self.metadata
                    )
            with trace.stage("query_routing"):
                if hasattr(selected, "selection"):
                    selection = selected.selection
                    token_usage = selected.token_usage
                    model = selected.model
                else:
                    selection = selected
                if isinstance(selection, dict):
                    selection = QuerySelection.model_validate(selection)
                selection_id = selection.query_id
                selection_parameters = selection.parameters
                trace.request_route = (
                    "unsupported" if selection_id == "unsupported" else "sql"
                )
            if selection_id == "unsupported":
                raise UnsupportedQuestionError(
                    selection.unsupported_reason
                    or "The question is not supported."
                )
            with trace.stage("security_checks"):
                validate_selection(selection_id, selection_parameters)
            with trace.stage("sql_execution"):
                execution: QueryExecution = execute_selection(
                    selection, database_path=self.database_path
                )
            return _validated_result(
                trace,
                question=normalized_question,
                metadata_variant=self.metadata_variant,
                selected_query_id=selection_id,
                parameters=selection_parameters,
                actual_answer=execution.rows,
                answer_text=format_answer(execution.rows),
                sql_template=execution.sql_template,
                sql_parameters=execution.parameters,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                token_usage=token_usage,
                model=model,
                unsupported=False,
                error=None,
            )
        except DailyQuotaExceededError:
            raise
        except UnsupportedQuestionError as error:
            return _validated_result(
                trace,
                question=normalized_question,
                metadata_variant=self.metadata_variant,
                selected_query_id=selection_id,
                parameters=selection_parameters,
                actual_answer=None,
                answer_text=None,
                sql_template=None,
                sql_parameters=(),
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                token_usage=token_usage,
                model=model,
                unsupported=True,
                error=str(error),
            )
        except LLMRequestError as error:
            return _validated_result(
                trace,
                question=normalized_question,
                metadata_variant=self.metadata_variant,
                selected_query_id=selection_id,
                parameters=selection_parameters,
                actual_answer=None,
                answer_text=None,
                sql_template=None,
                sql_parameters=(),
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                token_usage=token_usage,
                model=model,
                unsupported=False,
                error=str(error),
                api_failure=error.api_failure,
            )
        except NLQAError as error:
            return _validated_result(
                trace,
                question=normalized_question,
                metadata_variant=self.metadata_variant,
                selected_query_id=selection_id,
                parameters=selection_parameters,
                actual_answer=None,
                answer_text=None,
                sql_template=None,
                sql_parameters=(),
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                token_usage=token_usage,
                model=model,
                unsupported=False,
                error=str(error),
            )


def _validated_result(trace: TraceRecorder, **values: Any) -> QAResult:
    started = time.perf_counter()
    result = QAResult(
        **values,
        trace_id=trace.trace_id,
        stage_timings={},
        retry_count=trace.retry_count,
    )
    trace.set_stage(
        "response_validation",
        latency_ms=(time.perf_counter() - started) * 1000,
        status="success",
    )
    return replace(result, stage_timings=trace.snapshot())


def format_answer(rows: list[dict[str, Any]]) -> str:
    """Render deterministic result rows without generating or changing values."""
    formatted_rows = []
    for row in rows:
        formatted_fields = []
        for field, value in row.items():
            if value is None:
                rendered = "not applicable"
            elif "return_rate" in field:
                rendered = f"{float(value) * 100:.2f}%"
            elif any(
                marker in field
                for marker in ("revenue", "refund", "profit", "amount", "price", "cost")
            ):
                try:
                    rendered = f"${Decimal(str(value)):,.2f}"
                except (InvalidOperation, ValueError):
                    rendered = str(value)
            elif isinstance(value, int) and not isinstance(value, bool):
                rendered = f"{value:,}"
            else:
                rendered = str(value)
            formatted_fields.append(f"{field}: {rendered}")
        formatted_rows.append("; ".join(formatted_fields))
    return " | ".join(formatted_rows)
