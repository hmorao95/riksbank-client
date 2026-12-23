"""This module tests file exports and incremental updates."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the service's current day

import pandas as pd  # For reading the written files
import pytest  # For approx and raises
import responses  # For mocking the Riksbank APIs
from wrapkit.incremental import SchemaChangeError  # For the refused column change

from tests.conftest import (
    EUR,  # For the EUR code
    SWEA,  # For the SWEA root
    add_catalogue,  # For the catalogue answer
    add_route,  # For mocked answers
    load,  # For fixture payloads
)


def _obs_route(start: str, rows: list[dict[str, object]] | None = None) -> None:
    """This function registers an open-ended observations answer for SEKEURPMI."""
    add_route(
        f"{SWEA}/Observations/{EUR}/{start}",
        rows if rows is not None else "obs_sekeurpmi",
    )


@responses.activate
def test_exports(client, tmp_path):
    """This function checks that CSV, Excel and Parquet files are written through wrapkit."""
    add_catalogue()
    _obs_route("2026-11-25")
    assert client.to_csv(tmp_path / "a.csv", EUR, start="2026-11-25") == 13
    assert (
        client.to_excel(tmp_path / "a.xlsx", EUR, start="2026-11-25", wide=True) == 13
    )
    written = client.to_parquet(tmp_path / "a.parquet", EUR, start="2026-11-25")
    assert pd.read_parquet(written).shape == (13, 5)
    assert pd.read_csv(tmp_path / "a.csv")["series_code"].unique().tolist() == [EUR]


@responses.activate
def test_update_csv_first_run_then_up_to_date(client, tmp_path):
    """This function checks that the first run writes everything; a later run with nothing new keeps the file."""
    add_catalogue()
    _obs_route("1993-01-04")
    path = tmp_path / "rates.csv"
    first = client.update_csv(path, EUR)
    assert len(first) == 13

    # Later: the look-back window starts 30 days before the last stored date.
    _obs_route("2026-11-11")
    before = path.stat().st_mtime_ns
    again = client.update_csv(path)
    assert again.empty
    assert path.stat().st_mtime_ns == before


@responses.activate
def test_update_csv_appends_and_revises(client, tmp_path):
    """This function checks that new dates are appended and changed values overwrite the stored ones."""
    add_catalogue()
    _obs_route("1993-01-04")
    path = tmp_path / "rates.csv"
    client.update_csv(path, EUR)

    rows = load("obs_sekeurpmi")
    rows[-1]["value"] = 11.3  # a revision of 2026-12-11
    rows.append({"date": "2026-12-14", "value": 11.31})
    _obs_route("2026-12-11", rows[-2:])
    changed = client.update_csv(path, lookback_days=0)
    assert changed["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-12-11",
        "2026-12-14",
    ]
    stored = pd.read_csv(path)
    assert len(stored) == 14
    assert stored["value"].iloc[-2] == pytest.approx(11.3)


@responses.activate
def test_update_csv_empty_answer_keeps_file(client, tmp_path):
    """This function checks that an empty answer leaves a stored file byte-identical."""
    add_catalogue()
    _obs_route("1993-01-04")
    path = tmp_path / "rates.csv"
    client.update_csv(path, EUR)
    written = path.read_bytes()
    assert b"\r\n" not in written
    _obs_route("2026-12-11", [])
    assert client.update_csv(path, lookback_days=0).empty
    assert path.read_bytes() == written


@responses.activate
def test_update_csv_refuses_other_columns(client, tmp_path):
    """This function checks that a stored file with other columns raises SchemaChangeError and is left alone."""
    add_catalogue()
    _obs_route("1993-01-04")
    path = tmp_path / "rates.csv"
    client.update_csv(path, EUR)
    stored = pd.read_csv(path)
    stored["source"] = "manual"
    stored.to_csv(path, index=False)
    written = path.read_bytes()
    rows = load("obs_sekeurpmi")
    _obs_route("2026-12-11", rows[-1:])
    with pytest.raises(SchemaChangeError, match="source"):
        client.update_csv(path, lookback_days=0)
    assert path.read_bytes() == written


def test_update_csv_rejects_negative_lookback(client, tmp_path):
    """This function checks that a negative look-back is an error."""
    with pytest.raises(ValueError, match="lookback_days"):
        client.update_csv(tmp_path / "x.csv", EUR, lookback_days=-1)


def test_update_csv_needs_series_on_first_run(client, tmp_path):
    """This function checks that without a file, the series must be named."""
    with pytest.raises(ValueError, match="Provide series"):
        client.update_csv(tmp_path / "x.csv")


@responses.activate
def test_new_observations(client):
    """This function checks that only rows strictly after each stored series' last date come back."""
    add_catalogue()
    _obs_route("1993-01-04")
    have = client.get_observations(EUR)
    stored = have[have["date"] <= "2026-12-09"]

    _obs_route("2026-12-10", load("obs_sekeurpmi")[-2:])
    fresh = client.new_observations(stored)
    assert fresh["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-12-10",
        "2026-12-11",
    ]
    assert client.new_observations(None, EUR).shape[0] == 13


@responses.activate
def test_new_observations_when_today_is_stored(client, monkeypatch):
    """This function checks that nothing is asked, and nothing returned, once today's value is stored."""
    add_catalogue()
    _obs_route("1993-01-04")
    have = client.get_observations(EUR)
    calls = len(responses.calls)

    monkeypatch.setattr("riksbank.client._today", lambda: dt.date(2026, 12, 11))
    fresh = client.new_observations(have)
    assert fresh.empty
    assert fresh.columns.tolist() == have.columns.tolist()
    assert len(responses.calls) == calls

    # On a later day the new value is asked for.
    monkeypatch.setattr("riksbank.client._today", lambda: dt.date(2026, 12, 14))
    _obs_route("2026-12-12", [{"date": "2026-12-14", "value": 11.0}])
    assert len(client.new_observations(have)) == 1


def test_existing_must_be_tidy(client):
    """This function checks that a frame without the tidy columns is refused."""
    bad = pd.DataFrame({"date": ["2026-01-01"], "value": [1.0]})
    with pytest.raises(ValueError, match="missing required column"):
        client.new_observations(bad)


def test_empty_existing_file(client, tmp_path):
    """This function checks that a zero-byte file counts as no data."""
    empty = tmp_path / "empty.csv"
    empty.write_text("")
    with pytest.raises(ValueError, match="Provide series"):
        client.new_observations(empty)
