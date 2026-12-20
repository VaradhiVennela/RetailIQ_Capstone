"""Request-scoped tracing, safe JSONL logging, and configurable cost estimates."""

import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, ClassVar
from uuid import uuid4

from dotenv import dotenv_values

TRACE_STAGES = (
    "input_validation",
    "security_checks",
    "query_routing",
    "document_retrieval",
    "llm_generation",
    "sql_execution",
    "response_validation",
)


class TraceRecorder:
    """Collect actual timings and statuses for one assistant request."""

    def __init__(self) -> None:
        self.trace_id = str(uuid4())
        self._stages: dict[str, dict[str, Any]] = {}
        self.request_route: str | None = None
        self.requested_mode = "offline"
        self.live_request_count = 0
        self.retry_count = 0

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        if name not in TRACE_STAGES:
            raise ValueError(f"Unknown trace stage: {name}")
        started = time.perf_counter()
        try:
            yield
        except Exception:
            self._accumulate_stage(
                name,
                (time.perf_counter() - started) * 1000,
                "failed",
            )
            raise
        else:
            self._accumulate_stage(
                name,
                (time.perf_counter() - started) * 1000,
                "success",
            )

    def _accumulate_stage(self, name: str, duration_ms: float, status: str) -> None:
        previous = self._stages.get(name)
        previous_duration = previous["latency_ms"] if previous else 0.0
        total_duration = duration_ms + previous_duration
        final_status = (
            "failed"
            if status == "failed" or (previous and previous["status"] == "failed")
            else "success"
        )
        self._stages[name] = {
            "latency_ms": round(total_duration, 3),
            "status": final_status,
        }

    def mark_live_request(self) -> None:
        self.live_request_count += 1

    def set_stage(
        self,
        name: str,
        *,
        latency_ms: float,
        status: str,
    ) -> None:
        if name not in TRACE_STAGES:
            raise ValueError(f"Unknown trace stage: {name}")
        if status not in ("success", "failed", "skipped"):
            raise ValueError(f"Unknown stage status: {status}")
        self._stages[name] = {
            "latency_ms": round(max(0.0, latency_ms), 3),
            "status": status,
        }

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            stage: self._stages.get(
                stage,
                {"latency_ms": None, "status": "skipped"},
            ).copy()
            for stage in TRACE_STAGES
        }


def _pricing_configuration() -> dict[str, dict[str, Decimal | bool]]:
    configured = os.environ.get("RETAILIQ_TOKEN_PRICES_JSON")
    if configured is None:
        configured = (
            dotenv_values(Path(__file__).resolve().parents[1] / ".env").get(
                "RETAILIQ_TOKEN_PRICES_JSON"
            )
            or ""
        )
    if not configured.strip():
        return {}
    try:
        payload = json.loads(configured)
    except json.JSONDecodeError as error:
        raise ValueError(
            "RETAILIQ_TOKEN_PRICES_JSON must contain a JSON object."
        ) from error
    if not isinstance(payload, dict):
        raise TypeError("Token pricing configuration must be a JSON object.")

    prices: dict[str, dict[str, Decimal | bool]] = {}
    for model, rates in payload.items():
        if not isinstance(model, str) or not model or not isinstance(rates, dict):
            raise ValueError("Each token price must map a model name to an object.")
        if rates.get("verified") is not True:
            raise ValueError(
                f"Token pricing for {model!r} must be explicitly marked verified."
            )
        parsed: dict[str, Decimal | bool] = {"verified": True}
        for field in ("input_usd_per_million_tokens", "output_usd_per_million_tokens"):
            value = rates.get(field)
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                raise TypeError(f"Missing valid {field!r} for model {model!r}.")
            try:
                amount = Decimal(str(value))
            except InvalidOperation as error:
                raise ValueError(
                    f"Invalid {field!r} for model {model!r}."
                ) from error
            if not amount.is_finite() or amount < 0:
                raise ValueError(f"{field!r} must be a finite non-negative amount.")
            parsed[field] = amount
        prices[model] = parsed
    return prices


def _estimate_cost(
    model: str | None,
    token_usage: dict[str, int | None],
    traffic_type: str,
    prices: dict[str, dict[str, Decimal | bool]],
) -> tuple[float | None, str]:
    if traffic_type != "live":
        return None, "not_applicable"
    if model is None or model not in prices:
        return None, "pricing_unavailable"
    prompt_tokens = token_usage.get("prompt_tokens")
    candidate_tokens = token_usage.get("candidate_tokens")
    if (
        not isinstance(prompt_tokens, int)
        or isinstance(prompt_tokens, bool)
        or not isinstance(candidate_tokens, int)
        or isinstance(candidate_tokens, bool)
    ):
        return None, "token_usage_unavailable"
    price = prices[model]
    cost = (
        Decimal(prompt_tokens) * price["input_usd_per_million_tokens"]
        + Decimal(candidate_tokens) * price["output_usd_per_million_tokens"]
    ) / Decimal(1_000_000)
    rounded = cost.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
    return float(rounded), "estimated"


def response_error_category(error: str | None) -> str | None:
    if not error:
        return None
    normalized = error.casefold()
    if "quota" in normalized:
        return "DailyQuotaExceeded"
    if "configuration" in normalized or "api key" in normalized:
        return "LLMConfigurationError"
    if "citation" in normalized:
        return "CitationValidationError"
    if "unsafe" in normalized or "security" in normalized:
        return "SecurityGuardrailError"
    if "gemini" in normalized or "llm" in normalized:
        return "LLMRequestError"
    return "AssistantFallback"


class OperationalLogger:
    """Append sanitized request records to a local JSON Lines file."""

    _lock_guard: ClassVar[Any] = threading.Lock()
    _path_locks: ClassVar[dict[str, Any]] = {}

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._prices = _pricing_configuration()
        with self._lock_guard:
            self._lock = self._path_locks.setdefault(
                str(self.path).casefold(),
                threading.Lock(),
            )

    def log_response(
        self,
        *,
        trace: TraceRecorder,
        response: Any,
        total_latency_ms: float,
        requested_mode: str,
        traffic_type: str | None = None,
    ) -> dict[str, Any]:
        actual_traffic = traffic_type or (
            "live" if trace.live_request_count else "offline"
        )
        if actual_traffic not in ("development_test", "offline", "mocked", "live"):
            raise ValueError(f"Unsupported traffic type: {actual_traffic}")
        token_usage = (
            response.token_usage.model_dump()
            if response.token_usage is not None
            else {"prompt_tokens": None, "candidate_tokens": None, "total_tokens": None}
        )
        estimated_cost, cost_status = _estimate_cost(
            response.model,
            token_usage,
            actual_traffic,
            self._prices,
        )
        stage_data = trace.snapshot()
        route = "sql" if response.route == "nlqa" else (
            "rag" if response.route == "knowledge" else response.route
        )
        record = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "trace_id": trace.trace_id,
            "request_route": route,
            "answer_mode": response.answer_mode,
            "requested_mode": requested_mode,
            "model_name": response.model,
            "request_status": response.status,
            "total_latency_ms": round(max(0.0, total_latency_ms), 3),
            "stage_latencies_ms": {
                name: timing["latency_ms"] for name, timing in stage_data.items()
            },
            "stage_status": {
                name: timing["status"] for name, timing in stage_data.items()
            },
            "retrieved_chunk_count": len(response.retrieved_chunks),
            "citation_count": len(response.citations),
            "prompt_tokens": token_usage.get("prompt_tokens"),
            "candidate_tokens": token_usage.get("candidate_tokens"),
            "total_tokens": token_usage.get("total_tokens"),
            "retry_count": trace.retry_count,
            "error_category": (
                None
                if response.status in ("abstained", "blocked")
                else response_error_category(response.error)
            ),
            "security_rejected": response.status == "blocked",
            "traffic_type": actual_traffic,
            "live_request_count": trace.live_request_count,
            "estimated_api_cost_usd": estimated_cost,
            "cost_status": cost_status,
        }
        self.append(record)
        return record

    def log_failure(
        self,
        *,
        trace: TraceRecorder,
        error: Exception,
        total_latency_ms: float,
        requested_mode: str,
        traffic_type: str = "offline",
    ) -> dict[str, Any]:
        if traffic_type not in ("development_test", "offline", "mocked", "live"):
            raise ValueError(f"Unsupported traffic type: {traffic_type}")
        stage_data = trace.snapshot()
        record = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "trace_id": trace.trace_id,
            "request_route": trace.request_route or "unknown",
            "answer_mode": "offline",
            "requested_mode": requested_mode,
            "model_name": None,
            "request_status": "failed",
            "total_latency_ms": round(max(0.0, total_latency_ms), 3),
            "stage_latencies_ms": {
                name: timing["latency_ms"] for name, timing in stage_data.items()
            },
            "stage_status": {
                name: timing["status"] for name, timing in stage_data.items()
            },
            "retrieved_chunk_count": 0,
            "citation_count": 0,
            "prompt_tokens": None,
            "candidate_tokens": None,
            "total_tokens": None,
            "retry_count": trace.retry_count,
            "error_category": type(error).__name__,
            "security_rejected": False,
            "traffic_type": traffic_type,
            "live_request_count": trace.live_request_count,
            "estimated_api_cost_usd": None,
            "cost_status": "not_applicable" if traffic_type != "live" else "pricing_unavailable",
        }
        self.append(record)
        return record

    def log_nlqa_result(
        self,
        *,
        trace: TraceRecorder,
        result: Any,
        total_latency_ms: float,
        traffic_type: str | None = None,
    ) -> dict[str, Any]:
        actual_traffic = traffic_type or (
            "live" if trace.live_request_count else "offline"
        )
        if actual_traffic not in ("development_test", "offline", "mocked", "live"):
            raise ValueError(f"Unsupported traffic type: {actual_traffic}")
        status = (
            "abstained"
            if result.unsupported
            else "failed"
            if result.error
            else "answered"
        )
        token_usage = result.token_usage
        estimated_cost, cost_status = _estimate_cost(
            result.model,
            token_usage,
            actual_traffic,
            self._prices,
        )
        record = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "trace_id": trace.trace_id,
            "request_route": "unsupported" if result.unsupported else "sql",
            "answer_mode": "llm" if trace.live_request_count or result.model else "offline",
            "requested_mode": "llm",
            "model_name": result.model,
            "request_status": status,
            "total_latency_ms": round(max(0.0, total_latency_ms), 3),
            "stage_latencies_ms": {
                name: timing["latency_ms"]
                for name, timing in trace.snapshot().items()
            },
            "stage_status": {
                name: timing["status"] for name, timing in trace.snapshot().items()
            },
            "retrieved_chunk_count": 0,
            "citation_count": 0,
            "prompt_tokens": token_usage.get("prompt_tokens"),
            "candidate_tokens": token_usage.get("candidate_tokens"),
            "total_tokens": token_usage.get("total_tokens"),
            "retry_count": trace.retry_count,
            "error_category": (
                None
                if result.unsupported
                else response_error_category(result.error)
            ),
            "security_rejected": False,
            "traffic_type": actual_traffic,
            "live_request_count": trace.live_request_count,
            "estimated_api_cost_usd": estimated_cost,
            "cost_status": cost_status,
        }
        self.append(record)
        return record

    def append(self, record: dict[str, Any]) -> None:
        serialized = json.dumps(record, sort_keys=True, allow_nan=False)
        with self._lock, self.path.open("a", encoding="utf-8", newline="\n") as output:
            output.write(serialized + "\n")
