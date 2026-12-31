"""Errors raised by the services, each with a stable code.

Services know nothing about HTTP; the API maps each family below to a
status code in one place (``ivotrace.server.errors``), so a route only has
to document the codes it can return.
"""

from __future__ import annotations

from typing import Any, ClassVar


class ServiceError(Exception):
    """A failure the client can understand and act on."""

    code: ClassVar[str] = "SERVICE_ERROR"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(ServiceError, LookupError):
    """The resource does not exist."""


class ConflictError(ServiceError):
    """The request conflicts with the current state (a name is taken, a scan is finished...)."""


class InvalidRequestError(ServiceError, ValueError):
    """The request is well-formed but cannot be served (an unsupported source kind...)."""


class TooLargeError(ServiceError):
    """The request exceeds a size limit."""
