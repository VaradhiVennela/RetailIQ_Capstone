"""Gemini structured query selection; the model never returns executable SQL."""

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai_assistant.nlqa.errors import (
    DailyQuotaExceededError,
    LLMConfigurationError,
    LLMRequestError,
)
from ai_assistant.nlqa.query_catalog import QUERY_CATALOG

_MAX_REQUEST_ATTEMPTS = 2
_INITIAL_RETRY_DELAY_SECONDS = 1.0
_RETRYABLE_HTTP_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
PROMPT_VERSION = "nlqa-query-selection-v1"


def _daily_quota_error_info(error: genai_errors.APIError) -> dict[str, str | None] | None:
    if error.code != 429 or not isinstance(error.details, dict):
        return None
    body = error.details.get("error", error.details)
    if not isinstance(body, dict) or body.get("status", error.status) != "RESOURCE_EXHAUSTED":
        return None
    details = body.get("details", [])
    if not isinstance(details, list):
        return None

    quota_failure = next(
        (
            detail
            for detail in details
            if isinstance(detail, dict)
            and str(detail.get("@type", "")).endswith("QuotaFailure")
        ),
        None,
    )
    if quota_failure is None:
        return None

    violations = quota_failure.get("violations", [])
    if not isinstance(violations, list):
        return None
    for violation in violations:
        if not isinstance(violation, dict):
            continue
        quota_id = violation.get("quotaId")
        quota_metric = violation.get("quotaMetric")
        quota_description = violation.get("description")
        structured_values = [
            quota_id,
            quota_metric,
            quota_description,
            violation.get("quotaPeriod"),
            violation.get("period"),
        ]
        dimensions = violation.get("quotaDimensions")
        if isinstance(dimensions, dict):
            structured_values.extend(dimensions.values())
        normalized = "".join(
            character
            for value in structured_values
            if isinstance(value, str)
            for character in value.casefold()
            if character.isalnum()
        )
        if not any(
            marker in normalized
            for marker in ("perday", "daily", "daylimit", "per24hour")
        ):
            continue

        retry_info = next(
            (
                detail
                for detail in details
                if isinstance(detail, dict)
                and str(detail.get("@type", "")).endswith("RetryInfo")
            ),
            {},
        )
        retry_delay = retry_info.get("retryDelay")
        return {
            "quota_id": quota_id if isinstance(quota_id, str) else None,
            "quota_metric": quota_metric
            if isinstance(quota_metric, str)
            else None,
            "quota_description": quota_description
            if isinstance(quota_description, str)
            else None,
            "retry_delay": retry_delay if isinstance(retry_delay, str) else None,
        }
    return None


class QuerySelection(BaseModel):
    """Structured selector response; SQL is intentionally not an output field."""

    model_config = ConfigDict(extra="forbid")

    query_id: str = Field(description="An approved query ID from the supplied catalog.")
    parameters: dict[str, str] = Field(
        default_factory=dict,
        description="Only parameters required by the selected query; all values are strings.",
    )
    unsupported_reason: str | None = Field(
        default=None,
        description="Brief reason when query_id is 'unsupported'.",
    )


def _gemini_response_json_schema() -> dict[str, Any]:
    """Build Developer API-compatible JSON Schema from the strict Pydantic model.

    Pydantic emits ``additionalProperties`` for both ``extra='forbid'`` and
    ``dict[str, str]``. Gemini Developer API rejects that keyword, so remove it
    from the request schema; model_validate_json and the query catalogue remain
    the authoritative strict validation layers.
    """

    def remove_additional_properties(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: remove_additional_properties(item)
                for key, item in value.items()
                if key != "additionalProperties"
            }
        if isinstance(value, list):
            return [remove_additional_properties(item) for item in value]
        return value

    schema = remove_additional_properties(QuerySelection.model_json_schema())
    schema["properties"]["query_id"]["enum"] = [
        *sorted(QUERY_CATALOG),
        "unsupported",
    ]
    parameter_properties: dict[str, dict[str, Any]] = {}
    for template in QUERY_CATALOG.values():
        for name, specification in template.parameters.items():
            field_schema: dict[str, Any] = {"type": "string"}
            if "allowed_values" in specification:
                field_schema["enum"] = specification["allowed_values"]
            parameter_properties[name] = field_schema
    schema["properties"]["parameters"]["properties"] = parameter_properties
    return schema


@dataclass(frozen=True)
class LLMSelection:
    selection: QuerySelection
    token_usage: dict[str, int | None]
    model: str


class GeminiQuerySelector:
    """Select an approved catalog entry using Gemini JSON structured output."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        project_root: Path | None = None,
        client: Any | None = None,
    ) -> None:
        root = project_root or Path(__file__).resolve().parents[2]
        load_dotenv(root / ".env", override=False)
        configured_key = api_key or os.environ.get("GEMINI_API_KEY")
        configured_model = model or os.environ.get("GEMINI_MODEL")
        if not configured_key:
            raise LLMConfigurationError(
                "GEMINI_API_KEY is not configured. Set it in the environment or "
                "project .env; .env.example is only a template and is not loaded."
            )
        if not configured_model:
            raise LLMConfigurationError(
                "GEMINI_MODEL is not configured. Set a model that supports Gemini structured outputs."
            )
        self.model = configured_model
        try:
            self.client = client or genai.Client(
                api_key=configured_key,
                http_options=types.HttpOptions(
                    timeout=30_000,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        except (genai_errors.APIError, TypeError, ValueError) as error:
            raise LLMConfigurationError(
                f"Could not initialize the Gemini client: {error}"
            ) from error

    def select(
        self,
        question: str,
        metadata: dict[str, Any],
        *,
        before_request: Callable[[int], None] | None = None,
        after_request_error: Callable[[int, Exception, float], None] | None = None,
    ) -> LLMSelection:
        catalog = [
            QUERY_CATALOG[query_id].public_definition()
            for query_id in sorted(QUERY_CATALOG)
        ]
        prompt = (
            "Choose exactly one approved RetailIQ query ID for the business question. "
            "Return only the structured response. Never write SQL, invent data, "
            "or request a query not in the catalogue. If the question is unsupported "
            "or ambiguous, set query_id to 'unsupported' and provide an "
            "unsupported_reason. For month parameters use YYYY-MM; for region use "
            "one of the allowed values. Query ids and parameter requirements below "
            "are the only executable choices.\n\n"
            f"Question:\n{question}\n\n"
            f"Schema metadata:\n{json.dumps(metadata, sort_keys=True)}\n\n"
            f"Approved query definitions:\n{json.dumps(catalog, sort_keys=True)}"
        )
        for attempt in range(1, _MAX_REQUEST_ATTEMPTS + 1):
            if before_request is not None:
                before_request(attempt)
            request_started = time.perf_counter()
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_json_schema=_gemini_response_json_schema(),
                        temperature=0,
                    ),
                )
                break
            except (
                genai_errors.APIError,
                httpx2.TimeoutException,
                httpx2.ConnectError,
                TypeError,
                ValueError,
            ) as error:
                request_latency = round(
                    (time.perf_counter() - request_started) * 1000, 3
                )
                retryable = isinstance(
                    error, (httpx2.TimeoutException, httpx2.ConnectError)
                ) or (
                    isinstance(error, genai_errors.APIError)
                    and error.code in _RETRYABLE_HTTP_STATUS_CODES
                )
                request_failed = isinstance(
                    error,
                    (
                        genai_errors.APIError,
                        httpx2.TimeoutException,
                        httpx2.ConnectError,
                    ),
                )
                if after_request_error is not None and request_failed:
                    after_request_error(attempt, error, request_latency)
                daily_quota = (
                    _daily_quota_error_info(error)
                    if isinstance(error, genai_errors.APIError)
                    else None
                )
                if daily_quota is not None:
                    retry_delay = daily_quota["retry_delay"]
                    delay_text = retry_delay or "not provided"
                    raise DailyQuotaExceededError(
                        "Gemini daily quota exhausted. "
                        f"API retry delay: {delay_text}.",
                        retry_delay=retry_delay,
                        quota_id=daily_quota["quota_id"],
                        quota_metric=daily_quota["quota_metric"],
                        quota_description=daily_quota["quota_description"],
                    ) from error
                if not retryable or attempt == _MAX_REQUEST_ATTEMPTS:
                    raise LLMRequestError(
                        "Gemini query selection failed after "
                        f"{attempt} attempt(s): {type(error).__name__}: {error}",
                        api_failure=request_failed,
                    ) from error
                time.sleep(
                    _INITIAL_RETRY_DELAY_SECONDS * (2 ** (attempt - 1))
                )

        try:
            response_text = response.text
            if not response_text:
                raise LLMRequestError(
                    "Gemini returned no structured query selection."
                )
            selection = QuerySelection.model_validate_json(response_text)
        except ValidationError as error:
            raise LLMRequestError(
                f"Gemini response failed structured validation: {error}"
            ) from error
        usage = getattr(response, "usage_metadata", None)
        token_usage = {
            "prompt_tokens": getattr(usage, "prompt_token_count", None),
            "candidate_tokens": getattr(usage, "candidates_token_count", None),
            "total_tokens": getattr(usage, "total_token_count", None),
        }
        return LLMSelection(
            selection=selection,
            token_usage=token_usage,
            model=self.model,
        )
