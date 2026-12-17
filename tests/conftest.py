"""Shared pytest fixtures for the riksbank test-suite.

The JSON files in ``tests/fixtures`` are described in ``tests/fixtures/NOTICE.md``:
some are real answers recorded on 2026-12-11 and trimmed, others are made up
in the shape of the APIs' published OpenAPI documents.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import responses
from responses import matchers
from wrapkit.testing import cli_logger_fixture

from riksbank import RiksbankClient
from riksbank.cli import _CLI_HANDLER_FLAG

if TYPE_CHECKING:
    from collections.abc import Iterator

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
    """Return a fresh copy of a fixture.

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
    """Register a JSON answer, as the real service sends it.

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


def add_catalogue() -> None:
    """Register the SWEA catalogue (``Series?language=en``)."""
    add_route(f"{SWEA}/Series", "series_en", params={"language": "en"})


@pytest.fixture(autouse=True)
def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test anonymously, whatever the developer's environment holds."""
    monkeypatch.delenv("RIKSBANK_API_KEY", raising=False)


@pytest.fixture
def client() -> Iterator[RiksbankClient]:
    """Return an anonymous client without an on-disk cache."""
    with RiksbankClient(cache_dir=None) as instance:
        yield instance


@pytest.fixture(autouse=True)
def _home(isolated_home: Path) -> None:
    """Point the home directory at a temporary folder.

    ``DEFAULT_CACHE_DIR`` means ``~/.cache/riksbank``; tests must not touch
    the real home directory.
    """


# Undo any CLI logging setup a test made, so tests stay independent.
_reset_package_logger = cli_logger_fixture("riksbank", _CLI_HANDLER_FLAG)


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """Record wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget; the daily
    request ledger is kept in the test's folder.

    Returns:
        The seconds each sleep asked for, in order.
    """
    return wrapkit_sleeps
