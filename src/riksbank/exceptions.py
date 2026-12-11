"""Exception types raised by the :mod:`riksbank` package."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class RiksbankError(Exception):
    """Base class for all errors raised by this package."""


class RiksbankHTTPError(RiksbankError):
    """Raised when a Riksbank API answers with a non-success status code."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        """Store request context alongside the human-readable message.

        Args:
            status_code: HTTP status code returned by the service.
            url: URL that produced the error (it never holds the API key,
                which travels in a header).
            message: Optional detail extracted from the response body.
        """
        # Kept as attributes so callers can branch on them programmatically
        # instead of parsing the formatted message.
        self.status_code = status_code
        self.url = url
        self.detail = message
        # Only append the body detail when there is one, to avoid a dangling ": ".
        detail = f": {message}" if message else ""
        super().__init__(f"Riksbank request to {url} failed [{status_code}]{detail}")


class RateLimitExceededError(RiksbankHTTPError):
    """Raised when the API refuses a request for exceeding its call limit.

    Anonymous use allows 5 calls a minute and 1,000 a day per IP address; a
    free API key raises that to 200 a minute and 30,000 a week.
    """


class BlockedError(RiksbankError):
    """Raised when the answer is an HTML page instead of data.

    That usually means a gateway or bot-protection page. The client does not
    try to get past it.
    """


class SeriesNotFoundError(RiksbankError):
    """Raised when one or more requested series do not exist."""

    def __init__(self, codes: Iterable[str]) -> None:
        """Record the missing series identifiers.

        Args:
            codes: The identifiers the service does not know.
        """
        # Retained so callers catching the error know which codes were missing.
        self.codes = tuple(codes)
        super().__init__(f"Unknown Riksbank series: {', '.join(self.codes)}")
