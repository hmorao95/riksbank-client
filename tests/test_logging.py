"""This module tests the library's logging."""

from __future__ import annotations  # For postponed evaluation of annotations

import logging  # For log levels and the package logger

import responses  # For mocking the Riksbank APIs

from tests.conftest import (
    EUR,  # For the EUR code
    SWEA,  # For the SWEA root
    add_catalogue,  # For the catalogue answer
    add_route,  # For mocked answers
)


def test_library_is_silent_by_default():
    """This function checks that importing the package only attaches a NullHandler to its logger."""
    log = logging.getLogger("riksbank")
    assert any(isinstance(h, logging.NullHandler) for h in log.handlers)


@responses.activate
def test_requests_and_summaries_are_logged(client, caplog):
    """This function checks that each GET logs its path at DEBUG; each fetch a summary at INFO."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25", "obs_sekeurpmi")
    with caplog.at_level(logging.DEBUG, logger="riksbank"):
        client.get_observations(EUR, start="2026-11-25")

    assert "GET swea/v1/Series language=en" in caplog.text
    assert f"Series {EUR}: 13 observations" in caplog.text
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert info == [
        "Fetched the catalogue of 6 series",
        "Fetched 13 observations for 1 series",
    ]


@responses.activate
def test_key_is_masked_in_records(caplog):
    """This function checks that a record that quotes the key shows ``***`` instead."""
    from riksbank import RiksbankClient  # For a client built with a key

    RiksbankClient(api_key="secret-key-123456")
    with caplog.at_level(logging.DEBUG, logger="riksbank"):
        logging.getLogger("riksbank").warning("key secret-key-123456 used")
        logging.getLogger("riksbank").warning("?subscription-key=abc&x=1")
    assert "secret-key-123456" not in caplog.text
    assert "subscription-key=***" in caplog.text


@responses.activate
def test_request_line_has_the_encoded_query(client, caplog):
    """This function checks that the DEBUG request line shows the query URL-encoded, as sent."""
    from tests.conftest import MPD  # For the forecasts API root

    add_route(
        f"{MPD}/forecasts",
        {"data": []},
        params={"series": "SEQGDPNAASA", "policy_round_name": "2026:3"},
    )
    with caplog.at_level(logging.DEBUG, logger="riksbank"):
        client.get_forecasts("SEQGDPNAASA", policy_round="2026:3")
    assert (
        "GET monetary_policy_data/v1/forecasts "
        "series=SEQGDPNAASA&policy_round_name=2026%3A3" in caplog.text
    )
