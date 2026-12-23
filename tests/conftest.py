"""
This module provides shared pytest fixtures for the riksbank test-suite.

The JSON files in ``tests/fixtures`` are described in ``tests/fixtures/NOTICE.md``:
some are real answers recorded on 2026-12-11 and trimmed, others are made up
in the shape of the APIs' published OpenAPI documents.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import copy  # For handing out fresh fixture copies
import json  # For reading fixtures and encoding answers
from pathlib import Path  # For the fixtures folder and home paths
from typing import TYPE_CHECKING, Any  # For type-only imports and untyped JSON values

import pytest  # For fixtures and monkeypatching
import responses  # For registering mocked answers
from responses import matchers  # For matching the query parameters
from wrapkit.testing import cli_logger_fixture  # For wrapkit's CLI logger fixture

from riksbank import RiksbankClient  # For the client fixture
from riksbank.cli import (
    _CLI_HANDLER_FLAG,  # For the CLI handler flag the logger fixture resets
)

if TYPE_CHECKING:
    from collections.abc import Iterator  # For the generator fixture type hint

# wrapkit's fixtures: recorded sleeps, fresh throttles, an isolated home.
pytest_plugins = ["wrapkit.testing"]

# Root URLs every mocked ``responses`` route is registered against.
BASE = "https://api.riksbank.se"
SWEA = f"{BASE}/swea/v1"
SWESTR = f"{BASE}/swestr/v1"
MPD = f"{BASE}/monetary_policy_data/v1"

# Where the recorded answers live.
FIXTURES = Path(__file__).parent / "fixtures"

# Series used across the tests.
EUR = "SEKEURPMI"
USD = "SEKUSDPMI"
POLICY = "SECBREPOEFF"

_CACHE: dict[str, Any] = {}


def load(name: str) -> Any:
    """
    This function returns a fresh copy of a fixture.

    Args:
        name: The fixture's file name without ``.json``.

    Returns:
        The decoded JSON.
    """
    if name not in _CACHE:
        _CACHE[name] = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))
    return copy.deepcopy(_CACHE[name])


def add_route(
    url: str,
    payload: Any = None,
    *,
    params: dict[str, str] | None = None,
    status: int = 200,
    content_type: str = "application/json; charset=utf-8",
) -> None:
    """
    This function registers a JSON answer, as the real service sends it.

    Args:
        url: The full URL (without query).
        payload: The JSON to serve, a fixture name as ``str``, or ``None``
            for an empty body.
        params: When given, the route only matches exactly this query.
        status: The HTTP status.
        content_type: The answer's content type.
    """
    data = load(payload) if isinstance(payload, str) else payload
    body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode()
    match = [matchers.query_param_matcher(params)] if params is not None else []
    responses.add(
        responses.GET,
        url,
        body=body,
        status=status,
        content_type=content_type,
        match=match,
    )


def one_round_forecasts() -> dict[str, Any]:
    """
    This function returns the GDP forecasts as the service sends them for one policy round.

    With ``policy_round_name`` in the query, ``vintages`` is that round's
    object itself, not a list of rounds.

    Returns:
        The decoded JSON, holding round 2026:3.
    """
    payload: dict[str, Any] = load("forecasts_gdp")
    series = payload["data"][0]
    series["vintages"] = series["vintages"][0]
    return payload


def add_catalogue() -> None:
    """This function registers the SWEA catalogue (``Series?language=en``)."""
    add_route(f"{SWEA}/Series", "series_en", params={"language": "en"})


@pytest.fixture(autouse=True)
def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """This function runs every test anonymously, whatever the developer's environment holds."""
    monkeypatch.delenv("RIKSBANK_API_KEY", raising=False)


@pytest.fixture
def client() -> Iterator[RiksbankClient]:
    """This function returns an anonymous client without an on-disk cache."""
    with RiksbankClient(cache_dir=None) as instance:
        yield instance


@pytest.fixture(autouse=True)
def _home(isolated_home: Path) -> None:
    """
    This function points the home directory at a temporary folder.

    ``DEFAULT_CACHE_DIR`` means ``~/.cache/riksbank``; tests must not touch
    the real home directory.
    """


# Undo any CLI logging setup a test made, so tests stay independent.
_reset_package_logger = cli_logger_fixture("riksbank", _CLI_HANDLER_FLAG)


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """
    This function records wrapkit's throttle and retries sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget; the daily
    request ledger is kept in the test's folder.

    Returns:
        The seconds each sleep asked for, in order.
    """
    return wrapkit_sleeps
