"""Tests for the ``riksbank`` command line (python-fire), driven through ``main``."""

from __future__ import annotations

import io
import logging

import pandas as pd
import pytest
import responses

from riksbank.__main__ import _codes, _whole, cli, main
from tests.conftest import (
    EUR,
    MPD,
    SWEA,
    SWESTR,
    USD,
    add_catalogue,
    add_route,
    load,
)


def _frame(text: str) -> pd.DataFrame:
    """Read CSV output."""
    return pd.read_csv(io.StringIO(text))


def test_codes_are_flattened():
    """Fire's tuples and lists of identifiers are unpacked."""
    assert _codes(("A", ("B", "C"), ["D"])) == ["A", "B", "C", "D"]


@pytest.mark.parametrize("bad", ["7", 7.5, True])
def test_whole_numbers_only(bad):
    """Only a whole number is accepted."""
    with pytest.raises(ValueError, match="--lookback-days"):
        _whole(bad, "--lookback-days")


@responses.activate
def test_latest(capsys):
    """``riksbank latest`` prints CSV and returns it."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    out = main(["latest", EUR])
    assert _frame(out).to_dict("records") == [
        {"series_code": EUR, "date": "2026-12-11", "value": 11.2785}
    ]
    assert EUR in capsys.readouterr().out


@responses.activate
def test_latest_group_and_comma_codes():
    """``latest-group`` and ``A,B`` style identifiers."""
    add_route(f"{SWEA}/Observations/Latest/ByGroup/130", "latest_by_group")
    assert len(_frame(main(["latest-group", "130"]))) == 2
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    add_route(f"{SWEA}/Observations/Latest/{USD}", "latest_sekeurpmi")
    assert len(_frame(main(["latest", f"{EUR},{USD}"]))) == 2


@responses.activate
def test_catalogue_commands():
    """``series``, ``search`` and ``groups``."""
    add_catalogue()
    add_route(f"{SWEA}/Series/ByGroup/2", load("series_en")[:3])
    add_route(f"{SWEA}/Groups", "groups_en")
    assert len(_frame(main(["series"]))) == 6
    assert len(_frame(main(["series", "--group", "2"]))) == 3
    assert _frame(main(["search", "rate", "--open-only"]))["series_code"].tolist() == [
        "SECBREPOEFF",
        "SECBDEPOEFF",
    ]
    assert _frame(main(["groups"]))["group_id"].tolist() == [1, 11, 130, 131, 137, 2]


@responses.activate
def test_observations_wide():
    """``observations`` with bounds and ``--wide``."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25/2026-12-31", "obs_sekeurpmi")
    out = main(
        ["observations", EUR, "--start", "2026-11-25", "--end", "2026-12", "--wide"]
    )
    assert _frame(out).columns.tolist() == ["date", EUR]


@responses.activate
def test_year_bounds_parsed_as_numbers():
    """``--start 2026`` (an int to Fire) is read as a year."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-01-01/2026-12-31", "obs_sekeurpmi")
    assert (
        len(_frame(main(["observations", EUR, "--start", "2026", "--end", "2026"])))
        == 13
    )


@responses.activate
def test_aggregates_cross_rates_calendar():
    """``aggregates``, ``cross-rates`` and ``calendar``."""
    add_catalogue()
    add_route(f"{SWEA}/ObservationAggregates/{EUR}/M/2026-09-01", "agg_sekeurpmi_m")
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-01", "cross_usd_eur")
    add_route(f"{SWEA}/CalendarDays/2026-12-24/2026-12-31", "calendar_days")
    assert len(_frame(main(["aggregates", EUR, "--start", "2026-09"]))) == 3
    assert len(_frame(main(["cross-rates", USD, EUR, "--start", "2026-12-01"]))) == 9
    assert len(_frame(main(["calendar", "2026-12-24", "2026-12-31"]))) == 2


@responses.activate
def test_swestr_commands():
    """``swestr`` and ``swestr-latest``."""
    add_route(f"{SWESTR}/SWESTR", "swestr_range")
    add_route(f"{SWESTR}/latest/SWESTR", "swestr_latest")
    swestr = _frame(main(["swestr", "--start", "2026-12-01"]))
    assert swestr["publication_time"].tolist() == [
        "2026-12-09T08:00:00+00:00",
        "2026-12-10T08:00:00+00:00",
    ]
    assert len(_frame(main(["swestr-latest"]))) == 1


@responses.activate
def test_forecast_commands():
    """``policy-rounds``, ``forecast-series`` and ``forecasts``."""
    add_route(f"{MPD}/forecasts/policy_rounds", "policy_rounds")
    add_route(f"{MPD}/forecasts/series_ids", "forecast_series_ids")
    add_route(f"{MPD}/forecasts", "forecasts_gdp")
    assert main(["policy-rounds"]) == ["2026:3", "2026:2", "2026:1"]
    assert len(_frame(main(["forecast-series"]))) == 2
    out = main(["forecasts", "SEQGDPNAASA", "--policy-round", "2026:3"])
    assert len(_frame(out)) == 8


@responses.activate
def test_files_and_incremental(tmp_path):
    """``to-csv``, ``to-excel``, ``to-parquet``, ``update-csv``, ``new-observations``."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25", "obs_sekeurpmi")
    add_route(f"{SWEA}/Observations/{EUR}/1993-01-04", "obs_sekeurpmi")
    add_route(f"{SWEA}/Observations/{EUR}/2026-12-11", load("obs_sekeurpmi")[-1:])
    add_route(f"{SWEA}/Observations/{EUR}/2026-12-12", None, status=204)
    csv = tmp_path / "a.csv"
    assert (
        main(["to-csv", str(csv), EUR, "--start", "2026-11-25"])
        == f"Wrote 13 rows to {csv}"
    )
    xlsx = tmp_path / "a.xlsx"
    assert (
        main(["to-excel", str(xlsx), EUR, "--start", "2026-11-25"])
        == f"Wrote 13 rows to {xlsx}"
    )
    parquet = tmp_path / "a.parquet"
    assert main(["to-parquet", str(parquet), EUR, "--start", "2026-11-25"]).startswith(
        "Wrote "
    )
    path = tmp_path / "rates.csv"
    assert (
        main(["update-csv", str(path), EUR])
        == f"Added or revised 13 observations in {path}"
    )
    assert (
        main(["update-csv", str(path), "--lookback-days", "0"])
        == f"Added or revised 0 observations in {path}"
    )
    out = main(["new-observations", str(path)])
    assert out.strip() == "date,series_code,description,value,unit"


@responses.activate
def test_cache_dir_flag(tmp_path):
    """``--cache-dir`` stores answers; ``--no-cache`` wins over it."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    cache = tmp_path / "cache"
    main(["--cache-dir", str(cache), "latest", EUR])
    main(["--cache-dir", str(cache), "latest", EUR])
    assert len(responses.calls) == 1
    main(["--cache-dir", str(cache), "--no-cache", "latest", EUR])
    assert len(responses.calls) == 2


@responses.activate
def test_unknown_series_is_a_clean_error(capsys):
    """An unknown series prints one ``Error:`` line and exits 1."""
    add_route(f"{SWEA}/Observations/Latest/NOPE", None, status=204)
    with pytest.raises(SystemExit) as info:
        main(["latest", "NOPE"])
    assert info.value.code == 1
    assert capsys.readouterr().err.strip() == "Error: Unknown Riksbank series: NOPE"


def test_bad_language_is_a_clean_error(capsys):
    """An unknown language is reported, not a traceback."""
    with pytest.raises(SystemExit):
        main(["--lang", "fr", "latest", EUR])
    assert "lang must be one of en, sv" in capsys.readouterr().err


@responses.activate
def test_log_file_gets_debug_lines(tmp_path):
    """``--log-file`` keeps a full DEBUG log, including the request."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    log_file = tmp_path / "riksbank.log"
    main(["--log-file", str(log_file), "latest", EUR])
    for handler in logging.getLogger("riksbank").handlers:
        handler.flush()
    text = log_file.read_text("utf-8")
    assert f"GET swea/v1/Observations/Latest/{EUR}" in text
    assert f"HTTP 200 for swea/v1/Observations/Latest/{EUR}" in text


@responses.activate
def test_key_never_reaches_the_log(tmp_path, monkeypatch, capsys):
    """With a key from the environment, neither the log nor stderr shows it."""
    monkeypatch.setenv("RIKSBANK_API_KEY", "secret-key-123456")
    add_route(
        f"{SWEA}/Observations/Latest/{EUR}",
        {"message": "bad key secret-key-123456"},
        status=401,
    )
    log_file = tmp_path / "riksbank.log"
    with pytest.raises(SystemExit):
        main(["--log-file", str(log_file), "--log-level", "debug", "latest", EUR])
    for handler in logging.getLogger("riksbank").handlers:
        handler.flush()
    assert "secret-key-123456" not in log_file.read_text("utf-8")
    assert "secret-key-123456" not in capsys.readouterr().err


@responses.activate
def test_console_entry_point_returns_none(monkeypatch, capsys):
    """``cli()`` prints once and returns ``None``, so the script exits 0."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    monkeypatch.setattr("sys.argv", ["riksbank", "latest", EUR])
    assert cli() is None
    captured = capsys.readouterr()
    assert captured.out.count(EUR) == 1
    assert not captured.err
