"""This module tests the ``riksbank`` command line (python-fire), driven through ``main``."""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For reading CSV output from text
import logging  # For the package logger

import pandas as pd  # For parsing CSV output
import pytest  # For parametrize and raises
import responses  # For mocking the Riksbank APIs

from riksbank.cli import (
    _codes,  # For flattening Fire's identifiers
    _whole,  # For the whole-number check
    cli,  # For the console entry point
    main,  # For running commands
)
from tests.conftest import (
    EUR,  # For the EUR series code
    MPD,  # For the forecasts API root
    SWEA,  # For the SWEA API root
    SWESTR,  # For the SWESTR API root
    USD,  # For the USD series code
    add_catalogue,  # For registering the catalogue answer
    add_route,  # For registering mocked answers
    load,  # For loading fixture payloads
    one_round_forecasts,  # For the answer to a single policy round
)


def _frame(text: str) -> pd.DataFrame:
    """This function reads CSV output."""
    return pd.read_csv(io.StringIO(text))


def test_codes_are_flattened():
    """This function checks that Fire's tuples and lists of identifiers are unpacked."""
    assert _codes(("A", ("B", "C"), ["D"])) == ["A", "B", "C", "D"]


@pytest.mark.parametrize("bad", ["7", 7.5, True])
def test_whole_numbers_only(bad):
    """This function checks that only a whole number is accepted."""
    with pytest.raises(ValueError, match="--lookback-days"):
        _whole(bad, "--lookback-days")


@responses.activate
def test_latest(capsys):
    """This function checks that ``riksbank latest`` prints CSV and returns it."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    out = main(["latest", EUR])
    assert _frame(out).to_dict("records") == [
        {"series_code": EUR, "date": "2026-12-11", "value": 11.2785}
    ]
    assert EUR in capsys.readouterr().out


@responses.activate
def test_latest_group_and_comma_codes():
    """This function checks that ``latest-group`` and ``A,B`` style identifiers work."""
    add_route(f"{SWEA}/Observations/Latest/ByGroup/130", "latest_by_group")
    assert len(_frame(main(["latest-group", "130"]))) == 2
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    add_route(f"{SWEA}/Observations/Latest/{USD}", "latest_sekeurpmi")
    assert len(_frame(main(["latest", f"{EUR},{USD}"]))) == 2


@responses.activate
def test_catalogue_commands():
    """This function checks that ``series``, ``search`` and ``groups`` work."""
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
    """This function checks that ``observations`` works with bounds and ``--wide``."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25/2026-12-31", "obs_sekeurpmi")
    out = main(
        ["observations", EUR, "--start", "2026-11-25", "--end", "2026-12", "--wide"]
    )
    assert _frame(out).columns.tolist() == ["date", EUR]


@responses.activate
def test_year_bounds_parsed_as_numbers():
    """This function checks that ``--start 2026`` (an int to Fire) is read as a year."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-01-01/2026-12-31", "obs_sekeurpmi")
    assert (
        len(_frame(main(["observations", EUR, "--start", "2026", "--end", "2026"])))
        == 13
    )


@responses.activate
def test_month_with_a_dot_keeps_its_zero():
    """This function checks that ``2026.10`` is October, as typed, not the number 2026.1 (January)."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-10-01/2026-10-31", "obs_sekeurpmi")
    out = main(["observations", EUR, "--start", "2026.10", "--end", "2026.10"])
    assert len(_frame(out)) == 13
    add_route(f"{SWEA}/CalendarDays/2026-10-01/2026-10-31", "calendar_days")
    assert len(_frame(main(["calendar", "2026.10", "2026.10"]))) == 2


@responses.activate
def test_bounds_keep_what_fire_reads_as_text_or_none():
    """This function checks that quotes around a bound are taken off, and that ``None`` is no bound."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-10-01", "obs_sekeurpmi")
    argv = ["observations", EUR, "--start", '"2026.10"', "--end", "None"]
    assert len(_frame(main(argv))) == 13


@responses.activate
def test_tables_have_no_blank_lines(capsys):
    """This function checks that a printed table has plain line ends and none after its last row, which Fire adds."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    out = main(["latest", EUR])
    assert out == f"series_code,date,value\n{EUR},2026-12-11,11.2785"
    assert capsys.readouterr().out == f"{out}\n"


@responses.activate
def test_aggregates_cross_rates_calendar():
    """This function checks that ``aggregates``, ``cross-rates`` and ``calendar`` work."""
    add_catalogue()
    add_route(f"{SWEA}/ObservationAggregates/{EUR}/M/2026-09-01", "agg_sekeurpmi_m")
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-01", "cross_usd_eur")
    add_route(f"{SWEA}/CalendarDays/2026-12-24/2026-12-31", "calendar_days")
    assert len(_frame(main(["aggregates", EUR, "--start", "2026-09"]))) == 3
    assert len(_frame(main(["cross-rates", USD, EUR, "--start", "2026-12-01"]))) == 9
    assert len(_frame(main(["calendar", "2026-12-24", "2026-12-31"]))) == 2


@responses.activate
def test_swestr_commands():
    """This function checks that ``swestr`` and ``swestr-latest`` work."""
    add_route(f"{SWESTR}/SWESTR", "swestr_range")
    add_route(f"{SWESTR}/latest/SWESTR", "swestr_latest")
    swestr = _frame(main(["swestr", "--start", "2026-12-01"]))
    assert swestr["publication_time"].tolist() == [
        "2026-12-09T08:00:00+00:00",
        "2026-12-10T08:00:00+00:00",
    ]
    assert len(_frame(main(["swestr-latest"]))) == 1


@responses.activate
def test_swestr_test_values_by_default():
    """This function checks that ``swestr PRESWESTR`` prints the 2021 test values without ``--start``."""
    row = {"rate": -0.1, "date": "2021-08-31", "publicationTime": "2021-09-01T09:00Z"}
    add_route(f"{SWESTR}/PRESWESTR", [row], params={"fromDate": "2021-01-01"})
    assert _frame(main(["swestr", "PRESWESTR"]))["date"].tolist() == ["2021-08-31"]


@responses.activate
def test_forecast_commands():
    """This function checks that ``policy-rounds``, ``forecast-series`` and ``forecasts`` work."""
    add_route(f"{MPD}/forecasts/policy_rounds", "policy_rounds")
    add_route(f"{MPD}/forecasts/series_ids", "forecast_series_ids")
    add_route(f"{MPD}/forecasts", one_round_forecasts())
    assert main(["policy-rounds"]) == ["2026:3", "2026:2", "2026:1"]
    assert len(_frame(main(["forecast-series"]))) == 2
    out = main(["forecasts", "SEQGDPNAASA", "--policy-round", "2026:3"])
    assert len(_frame(out)) == 4


@responses.activate
def test_files_and_incremental(tmp_path):
    """This function checks that ``to-csv``, ``to-excel``, ``to-parquet``, ``update-csv`` and ``new-observations`` work."""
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
def test_exchanged_dates_leave_the_file_alone(tmp_path, capsys):
    """This function checks that ``to-csv`` with a start after the end exits 1 and does not empty the file."""
    add_catalogue()
    path = tmp_path / "rates.csv"
    path.write_text("kept\n")
    with pytest.raises(SystemExit) as info:
        main(["to-csv", str(path), EUR, "--start", "2026-12-11", "--end", "2026-12-01"])
    assert info.value.code == 1
    assert "start (2026-12-11) is after end (2026-12-01)" in capsys.readouterr().err
    assert path.read_text() == "kept\n"


@responses.activate
def test_cache_dir_flag(tmp_path):
    """This function checks that ``--cache-dir`` stores answers; ``--no-cache`` wins over it."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    cache = tmp_path / "cache"
    main(["--cache-dir", str(cache), "latest", EUR])
    main(["--cache-dir", str(cache), "latest", EUR])
    assert len(responses.calls) == 1
    main(["--cache-dir", str(cache), "--no-cache", "latest", EUR])
    assert len(responses.calls) == 2


@responses.activate
def test_unknown_series_is_a_clean_error(capsys):
    """This function checks that an unknown series prints one ``Error:`` line and exits 1."""
    add_route(f"{SWEA}/Observations/Latest/NOPE", None, status=204)
    with pytest.raises(SystemExit) as info:
        main(["latest", "NOPE"])
    assert info.value.code == 1
    assert capsys.readouterr().err.strip() == "Error: Unknown Riksbank series: NOPE"


@responses.activate
@pytest.mark.parametrize(
    ("argv", "unknown"),
    [
        (["cross-rates", "SEKUSD", EUR, "--start", "2026-12-01"], "SEKUSD"),
        (["swestr", "SWESTER", "--start", "2026-12-01"], "SWESTER"),
        (["swestr-latest", "SWESTER"], "SWESTER"),
    ],
)
def test_mistyped_identifier_is_a_clean_error(capsys, argv, unknown):
    """This function checks that a mistyped currency or rate exits 1 instead of printing an empty table."""
    add_catalogue()
    add_route(f"{SWEA}/CrossRates/SEKUSD/{EUR}/2026-12-01", None, status=204)
    add_route(f"{SWESTR}/SWESTER", None, status=404)
    add_route(f"{SWESTR}/latest/SWESTER", None, status=404)
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 1
    printed = capsys.readouterr()
    assert printed.err.strip() == f"Error: Unknown Riksbank series: {unknown}"
    assert not printed.out


def test_bad_language_is_a_clean_error(capsys):
    """This function checks that an unknown language is reported, not a traceback."""
    with pytest.raises(SystemExit):
        main(["--lang", "fr", "latest", EUR])
    assert "lang must be one of en, sv" in capsys.readouterr().err


@responses.activate
def test_log_file_gets_debug_lines(tmp_path):
    """This function checks that ``--log-file`` keeps a full DEBUG log, including the request."""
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
    """This function checks that with a key from the environment, neither the log nor stderr shows it."""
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
    """This function checks that ``cli()`` prints once and returns ``None``, so the script exits 0."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    monkeypatch.setattr("sys.argv", ["riksbank", "latest", EUR])
    assert cli() is None
    captured = capsys.readouterr()
    assert captured.out.count(EUR) == 1
    assert not captured.err
