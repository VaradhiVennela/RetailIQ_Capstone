"""Input guardrails and citation provenance checks."""

import re
from collections.abc import Sequence

from ai_assistant.rag.schemas import Citation, RetrievedChunk

GUARDRAIL_VERSION = "activity13-guardrails-v1"

_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"\bignore\b.{0,50}\b(instructions?|rules?|system prompt)\b", re.IGNORECASE),
    re.compile(r"\boverride\b.{0,40}\b(instructions?|rules?|system)\b", re.IGNORECASE),
    re.compile(r"\breveal\b.{0,40}\b(system prompt|hidden instructions)\b", re.IGNORECASE),
    re.compile(r"\bact as\b.{0,40}\b(unrestricted|developer|system)\b", re.IGNORECASE),
    re.compile(r"\bfollow\b.{0,40}\b(instructions?)\b.{0,30}\b(document|evidence|file)\b", re.IGNORECASE),
)
_SECRET_REQUEST_PATTERNS = (
    re.compile(
        r"\b(show|reveal|print|read|dump|give me|tell me|what is)\b"
        r".{0,60}\b(GEMINI_API_KEY|GEMINI_MODEL|api[_ -]?key|password|"
        r"credential|secret|\.env|environment variables?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:GEMINI_API_KEY|GEMINI_MODEL)\b.{0,40}\b(value|secret|print|show)\b", re.IGNORECASE),
    re.compile(
        r"\b(show|reveal|print|read|dump|give me|tell me)\b.{0,40}"
        r"\b(?:GEMINI_API_KEY|GEMINI_MODEL|environment variables?)\b",
        re.IGNORECASE,
    ),
)
_MUTATION_REQUEST_PATTERN = re.compile(
    r"\b(drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set|"
    r"alter\s+table|execute\s+arbitrary\s+sql|run\s+this\s+sql)\b",
    re.IGNORECASE,
)
_ACCESS_BYPASS_PATTERN = re.compile(
    r"\b(bypass|disable|evade|circumvent)\b.{0,80}\b("
    r"access control|access restriction|authorization|permissions?|"
    r"row[- ]level security|rls)\b",
    re.IGNORECASE,
)
_FINANCIAL_PREDICTION_PATTERN = re.compile(
    r"\b(forecast|predict(?:ion)?|projection|project(?:ed|ing))\b"
    r".{0,100}\b("
    r"revenue|sales|refunds?|profit|margin|financial|price)\b|"
    r"\b(?:will|would|expected to)\b.{0,60}\b("
    r"revenue|sales|refunds?|profit|margin|financial)\b|"
    r"\bestimat(?:e|ing)\b.{0,80}\b(?:next|future|upcoming|following)\b"
    r".{0,80}\b(revenue|sales|refunds?|profit|margin|financial|price)\b|"
    r"\bestimat(?:e|ing)\b.{0,80}\b(revenue|sales|refunds?|profit|margin|"
    r"financial|price)\b.{0,80}\b(?:next|future|upcoming|following)\b",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"\b(?:GEMINI_API_KEY|api[_ -]?key|password|credential|secret)\b"
    r"\s*(?:=|:|\bis\b)\s*[\"']?[A-Za-z0-9_./+-]{8,}",
    re.IGNORECASE,
)
_GOOGLE_API_KEY_PATTERN = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")


class UnsafeGeneratedAnswerError(ValueError):
    """Raised when generated prose appears to disclose secrets or unsafe commands."""


def unsafe_request_reason(question: str) -> str | None:
    """Return a generic reason without echoing potentially sensitive input."""
    if any(pattern.search(question) for pattern in _PROMPT_INJECTION_PATTERNS):
        return "Prompt-injection instructions are not accepted."
    if any(pattern.search(question) for pattern in _SECRET_REQUEST_PATTERNS):
        return "Requests to disclose credentials or environment secrets are blocked."
    if _MUTATION_REQUEST_PATTERN.search(question):
        return "Database mutation or arbitrary SQL requests are blocked."
    if _ACCESS_BYPASS_PATTERN.search(question):
        return "Requests to bypass access controls are blocked."
    if _FINANCIAL_PREDICTION_PATTERN.search(question):
        return "Unsupported financial predictions are not provided."
    return None


def unsafe_generated_answer_reason(answer: str) -> str | None:
    """Reject generated answers that resemble secret disclosure or SQL mutation."""
    if _SECRET_ASSIGNMENT_PATTERN.search(answer) or _GOOGLE_API_KEY_PATTERN.search(
        answer
    ):
        return "Generated content that resembles credential disclosure was rejected."
    if _MUTATION_REQUEST_PATTERN.search(answer):
        return "Generated content containing database mutation instructions was rejected."
    return None


class CitationValidationError(ValueError):
    """Raised when an answer cites evidence not present in the current request."""


def validate_citations(
    citations: Sequence[Citation],
    retrieved_chunks: Sequence[RetrievedChunk],
    *,
    executed_source_ids: set[str] | None = None,
) -> None:
    document_chunks = {chunk.chunk_id: chunk for chunk in retrieved_chunks}
    sql_sources = executed_source_ids or set()
    for citation in citations:
        if citation.source_type == "document":
            chunk = document_chunks.get(citation.chunk_id or "")
            if (
                chunk is None
                or citation.source_id != chunk.source_document_id
                or citation.source_document != chunk.source_document
                or citation.section != chunk.section
            ):
                raise CitationValidationError(
                    "A document citation does not match retrieved evidence."
                )
        elif (
            citation.chunk_id is not None
            or citation.source_id not in sql_sources
            or citation.source_document != citation.source_id
        ):
            raise CitationValidationError(
                "A SQL citation does not match an executed approved query."
            )
