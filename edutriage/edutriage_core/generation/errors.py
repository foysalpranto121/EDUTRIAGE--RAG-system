"""Errors raised by the generator client."""

from __future__ import annotations


class LLMError(Exception):
    """The generator answered, but the answer was unusable.

    HTTP error, malformed body, or output that does not match the schema.
    """

    code = "llm_error"

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class LLMUnavailable(LLMError):
    """The generator server could not be reached, or did not answer in time."""

    code = "llm_unavailable"

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message, detail=detail)
