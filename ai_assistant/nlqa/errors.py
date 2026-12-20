"""Domain errors for the RetailIQ natural-language Q&A component."""


class NLQAError(RuntimeError):
    """Base error for a safe, user-facing Q&A failure."""


class LLMConfigurationError(NLQAError):
    """The Gemini client cannot be configured from the current environment."""


class LLMRequestError(NLQAError):
    """Gemini did not return a valid structured query selection."""

    def __init__(self, message: str, *, api_failure: bool = False) -> None:
        super().__init__(message)
        self.api_failure = api_failure


class DailyQuotaExceededError(LLMRequestError):
    """Gemini's structured quota details indicate an exhausted daily quota."""

    def __init__(
        self,
        message: str,
        *,
        retry_delay: str | None,
        quota_id: str | None,
        quota_metric: str | None,
        quota_description: str | None,
    ) -> None:
        super().__init__(message, api_failure=True)
        self.retry_delay = retry_delay
        self.quota_id = quota_id
        self.quota_metric = quota_metric
        self.quota_description = quota_description


class QuerySelectionError(NLQAError):
    """A selected query or its parameters are not in the approved catalogue."""


class UnsupportedQuestionError(NLQAError):
    """The user question is outside the approved analytical query catalogue."""


class EvaluationBlockedError(NLQAError):
    """An evaluation could not run because its required model is unavailable."""
