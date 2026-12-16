"""Retry support for explicitly retryable task failures."""

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class TaskFailure(RuntimeError):
    """A task failure with an explicit retryability classification."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class RetryExhausted(RuntimeError):
    """Raised when a task stops, either permanently or at its attempt limit."""

    def __init__(
        self,
        message: str,
        *,
        attempt_count: int,
        errors: list[dict[str, str]],
        last_error: Exception,
    ) -> None:
        super().__init__(message)
        self.attempt_count = attempt_count
        self.errors = errors
        self.last_error = last_error


@dataclass(frozen=True)
class RetryResult:
    value: Any
    attempt_count: int
    errors: list[dict[str, str]]
    backoff_seconds: list[float]


def _is_retryable(error: Exception) -> bool:
    if isinstance(error, TaskFailure):
        return error.retryable
    return isinstance(error, subprocess.TimeoutExpired)


def run_with_retry(
    action: Callable[[float], Any],
    *,
    max_attempts: int,
    backoff_base_seconds: float,
    timeout_seconds: float,
    sleeper: Callable[[float], None] = time.sleep,
) -> RetryResult:
    """Run action with capped exponential backoff; unknown failures are terminal."""
    if not 1 <= max_attempts <= 3:
        raise ValueError("max_attempts must be between 1 and 3.")

    errors: list[dict[str, str]] = []
    delays: list[float] = []
    for attempt in range(1, max_attempts + 1):
        try:
            return RetryResult(
                value=action(timeout_seconds),
                attempt_count=attempt,
                errors=errors,
                backoff_seconds=delays,
            )
        except Exception as error:
            errors.append(
                {"type": type(error).__name__, "message": str(error)}
            )
            retryable = _is_retryable(error)
            if not retryable or attempt == max_attempts:
                raise RetryExhausted(
                    str(error),
                    attempt_count=attempt,
                    errors=errors,
                    last_error=error,
                ) from error
            delay = backoff_base_seconds * (2 ** (attempt - 1))
            delays.append(delay)
            sleeper(delay)

    raise AssertionError("Retry loop exited without returning or raising.")
