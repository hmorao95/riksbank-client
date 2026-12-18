"""This module tests the data models."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the expected dates

import pytest  # For raises

from riksbank.models import (
    LatestObservation,  # For the latest-observation model
    SeriesInfo,  # For the series model
    api_date,  # For the date reader
)
from tests.conftest import load  # For loading fixture payloads


def test_api_date():
    """This function checks that a date or a timestamp reads as its calendar date."""
    assert api_date("2026-12-11") == dt.date(2026, 12, 11)
    assert api_date("2026-12-11T09:00:00+01:00") == dt.date(2026, 12, 11)


def test_api_date_rejects_garbage():
    """This function checks that text that is not a date is an error naming the API."""
    with pytest.raises(ValueError, match="Unexpected date in SWESTR response"):
        api_date("soon", "SWESTR")


def test_series_info_from_dict():
    """This function checks that every field of a catalogue object is surfaced."""
    raw = load("series_en")[2]
    info = SeriesInfo.from_dict(raw)
    assert info.series_id == "SECBMARGEFF"
    assert info.closed
    assert info.last_date == dt.date(1994, 5, 31)
    assert info.raw is raw


def test_series_info_with_missing_fields():
    """This function checks that missing dates and group stay ``None``; the short name is the fallback."""
    info = SeriesInfo.from_dict({"seriesId": "X", "shortDescription": "Short"})
    assert info.group_id is None
    assert info.first_date is None
    assert info.description == "Short"


def test_latest_observation():
    """This function checks that the latest-value answer becomes a typed observation."""
    obs = LatestObservation.from_dict("SEKEURPMI", load("latest_sekeurpmi"))
    assert obs == LatestObservation("SEKEURPMI", dt.date(2026, 12, 11), 11.2785)
