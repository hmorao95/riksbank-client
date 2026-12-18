"""This module tests the exception types in :mod:`riksbank.exceptions`."""

from __future__ import annotations  # For postponed evaluation of annotations

import pytest  # For parametrize

from riksbank.exceptions import (
    BlockedError,  # For the blocked-answer error
    RateLimitExceededError,  # For the rate-limit error
    RiksbankError,  # For the base error
    RiksbankHTTPError,  # For the HTTP error
    SeriesNotFoundError,  # For the unknown-series error
)


@pytest.mark.parametrize(
    "error",
    [RiksbankHTTPError, RateLimitExceededError, BlockedError, SeriesNotFoundError],
)
def test_every_error_is_a_riksbank_error(error):
    """This function checks that every package error derives from RiksbankError."""
    assert issubclass(error, RiksbankError)


def test_rate_limit_is_an_http_error():
    """This function checks that RateLimitExceededError is a RiksbankHTTPError."""
    assert issubclass(RateLimitExceededError, RiksbankHTTPError)


def test_http_error_keeps_its_context():
    """This function checks that RiksbankHTTPError keeps the status, URL and detail as attributes."""
    error = RiksbankHTTPError(429, "https://example.test/x", "Too many calls")
    assert (error.status_code, error.url, error.detail) == (
        429,
        "https://example.test/x",
        "Too many calls",
    )
    assert (
        str(error)
        == "Riksbank request to https://example.test/x failed [429]: Too many calls"
    )


def test_http_error_without_detail():
    """This function checks that without a detail, the message ends at the status."""
    error = RiksbankHTTPError(500, "https://example.test/x")
    assert str(error) == "Riksbank request to https://example.test/x failed [500]"


def test_series_not_found_lists_the_codes():
    """This function checks that SeriesNotFoundError records and names the unknown series."""
    error = SeriesNotFoundError(iter(["SEKEURPMI", "NOPE"]))
    assert error.codes == ("SEKEURPMI", "NOPE")
    assert str(error) == "Unknown Riksbank series: SEKEURPMI, NOPE"
