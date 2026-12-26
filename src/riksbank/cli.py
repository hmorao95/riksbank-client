"""
This module provides the command-line interface for the :mod:`riksbank` package, powered by python-fire.

`Fire <https://github.com/google/python-fire>`_ turns the :class:`RiksbankCLI`
class into a CLI: each public method becomes a subcommand and its parameters
become flags. ``--lang``, ``--log-level``, ``--log-file``,
``--requests-per-second``, ``--cache-dir`` and ``--no-cache`` are constructor
flags shared by every subcommand. An API key, if you have one, is read from
the ``RIKSBANK_API_KEY`` environment variable (never from a flag, so it stays
out of the shell history).

Tables print as CSV on stdout.

Examples:
    The catalogue, a search and the group tree::

        riksbank series
        riksbank search "government bond 10"
        riksbank groups

    Latest values, observations, aggregates and cross rates::

        riksbank latest SEKEURPMI SECBREPOEFF
        riksbank observations SEKEURPMI SEKUSDPMI --start 2026-01 --wide
        riksbank aggregates SEKEURPMI --aggregation M --start 2026
        riksbank cross-rates SEKUSDPMI SEKEURPMI --start 2026-12-01

    SWESTR and the Monetary Policy Report forecasts::

        riksbank swestr --start 2026-12-01
        riksbank forecasts SEQGDPNAASA --policy-round 2026:3

    Files and incremental updates::

        riksbank to-csv rates.csv SEKEURPMI SECBREPOEFF --start 2020
        riksbank update-csv rates.csv
"""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For rewrapping stdout and stderr as UTF-8
import sys  # For the standard output streams
from typing import TYPE_CHECKING, Any  # For type-only imports and Fire's untyped values

import pandas as pd  # For rendering frames as CSV
import requests  # For network errors reported as one line
from wrapkit.cli import (
    as_text,  # For arguments Fire read as numbers
    run,  # For running Fire
    set_parse_fns,  # For dates kept as typed
)
from wrapkit.http import QuotaExhausted  # For the quota error reported as one line
from wrapkit.log import (
    configure_logging,  # For attaching the CLI log handlers
    package_logger,  # For the package logger
)

from riksbank.client import (
    DEFAULT_LOOKBACK_DAYS,  # For the look-back default
    RiksbankClient,  # For the client the CLI drives
)
from riksbank.exceptions import RiksbankError  # For package errors reported as one line

if TYPE_CHECKING:
    from wrapkit.cache import CacheDir  # For the cache folder type hint

# The package logger (the client logs to it); the CLI attaches its handlers here.
_log = package_logger("riksbank")

# Marks the handlers the CLI installs, so reconfiguring replaces them instead of
# stacking duplicates.
_CLI_HANDLER_FLAG = "_riksbank_cli_handler"

# Boolean flags, pinned to ``True`` so a bare flag works in any position
# (``riksbank observations --wide SEKEURPMI``, ``riksbank --no-cache ...``).
_BOOL_FLAGS = ("wide", "no_cache", "open_only", "all_publications")


def _codes(values: tuple[Any, ...]) -> list[str]:
    """
    This function flattens the positional series identifiers Fire hands over into text.

    Fire reads ``riksbank latest A,B`` (or ``[A,B]``) as one tuple (list)
    argument rather than two identifiers, so nested tuples and lists are
    unpacked.

    Args:
        values: The positional identifiers, each one or a tuple/list of them.

    Returns:
        The identifiers, in order, as text.
    """
    flat: list[str] = []
    for value in values:
        if isinstance(value, (tuple, list)):
            flat.extend(str(v) for v in value)
        else:
            flat.append(str(value))
    return flat


def _whole(value: Any, flag: str) -> int:
    """
    This function validates a whole-number flag.

    Args:
        value: What Fire parsed (an int, or text it could not read as one).
        flag: The flag's name, for the error message.

    Returns:
        The number.

    Raises:
        ValueError: If ``value`` is not a whole number.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    msg = f"{flag} must be a whole number, got {value!r}."
    raise ValueError(msg)


def _bound(text: str) -> str | None:
    """
    This function reads ``--start`` and ``--end`` as typed.

    Fire on its own reads the month ``2026.10`` as the number 2026.1, which is
    January. Quotes around the text and the word ``None`` keep the meaning
    Fire gives them.

    Args:
        text: What was typed.

    Returns:
        The bound, or ``None`` for no bound.
    """
    bare = text.strip("\"'")
    return None if bare == "None" else bare


def _csv(frame: pd.DataFrame) -> str:
    """
    This function renders a frame as CSV text with ISO dates.

    Args:
        frame: Any result frame.

    Returns:
        The CSV text. Dates print as ``YYYY-MM-DD``; timestamps with a time
        zone (SWESTR's ``publication_time``) keep their time, in ISO 8601.
        Lines end in a line feed alone, which Windows turns into its own line
        end when the text is printed; the last line has none, as Fire adds it.
    """
    out = frame.copy()
    for col in out.columns:
        if isinstance(out[col].dtype, pd.DatetimeTZDtype):
            out[col] = out[col].map(lambda ts: ts.isoformat(), na_action="ignore")
    text = out.to_csv(index=False, date_format="%Y-%m-%d", lineterminator="\n")
    return text.removesuffix("\n")


class RiksbankCLI:
    """This class queries the Sveriges Riksbank open APIs from the command line."""

    def __init__(
        self,
        lang: str = "en",
        log_level: str = "WARNING",
        log_file: str | None = None,
        requests_per_second: float | None = None,
        cache_dir: str | None = None,
        no_cache: bool = False,
    ) -> None:
        """
        This method captures options shared by every subcommand and sets up logging.

        Args:
            lang: Language of the SWEA catalogue (``en`` or ``sv``).
            log_level: Console log threshold: ``DEBUG``, ``INFO``, ``WARNING``
                (default, quiet) or ``ERROR``. Log lines go to stderr, so command
                output on stdout stays clean.
            log_file: Append a full DEBUG log with timestamps to this file.
            requests_per_second: Request rate; default the most the limit
                allows (one request every 12 s without a key). A slower rate is
                fine; a faster one is an error.
            cache_dir: Cache answers in this directory (off by default).
            no_cache: Do not use a cache, even with ``--cache-dir``.
        """
        configure_logging(
            _log, log_level, str(log_file) if log_file else None, flag=_CLI_HANDLER_FLAG
        )
        # Stored privately so Fire does not expose them as their own subcommands.
        self._lang = str(lang)
        self._requests_per_second = requests_per_second
        self._cache_dir = cache_dir
        self._no_cache = no_cache

    def _client(self) -> RiksbankClient:
        """
        This method builds a client configured with the shared options.

        Returns:
            A new :class:`RiksbankClient` (with the key from the environment).
        """
        cache_dir: CacheDir = None
        if self._cache_dir and not self._no_cache:
            cache_dir = str(self._cache_dir)
        return RiksbankClient(
            lang=self._lang,
            requests_per_second=self._requests_per_second,
            cache_dir=cache_dir,
        )

    # -- catalogue ---------------------------------------------------------

    def series(self, group: int | None = None) -> str:
        """
        This method lists the SWEA series (all, or one group's) as CSV.

        Args:
            group: Only the series of this group id.

        Returns:
            The catalogue as CSV text.
        """
        group_id = _whole(group, "--group") if group is not None else None
        with self._client() as client:
            return _csv(client.series_frame(group_id))

    def search(self, query: str, open_only: bool = False) -> str:
        """
        This method searches the SWEA catalogue; every word must match.

        Args:
            query: Words to look for (in identifiers, descriptions, source).
            open_only: Leave discontinued series out.

        Returns:
            The matching series as CSV text.
        """
        with self._client() as client:
            return _csv(client.search_series(str(query), include_closed=not open_only))

    def groups(self) -> str:
        """
        This method lists the SWEA group tree as CSV.

        Returns:
            One row per group (id, name, description, parent, depth).
        """
        with self._client() as client:
            return _csv(client.groups_frame())

    # -- SWEA data ---------------------------------------------------------

    def latest(self, *series: str) -> str:
        """
        This method shows the latest observation of one or more series as CSV.

        Args:
            *series: SWEA series identifiers.

        Returns:
            One row per series: identifier, date and value.
        """
        with self._client() as client:
            return _csv(client.latest_frame(_codes(series)))

    def latest_group(self, group: int) -> str:
        """
        This method shows the latest observation of every series in a group as CSV.

        Args:
            group: The group id (``130``: currencies against SEK).

        Returns:
            One row per series: identifier, date and value.
        """
        with self._client() as client:
            return _csv(client.latest_by_group(_whole(group, "group")))

    def observations(
        self,
        *series: str,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method fetches observations and returns them as CSV text (printed to stdout).

        Args:
            *series: SWEA series identifiers.
            start: First date or period (``2020``, ``2020-06``, ``2020-06-15``).
            end: Last date or period (a period covers all of it).
            wide: Pivot to one column per series.

        Returns:
            The observations rendered as CSV text.
        """
        with self._client() as client:
            frame = client.get_observations(
                _codes(series), start=as_text(start), end=as_text(end), wide=wide
            )
        return _csv(frame)

    def aggregates(
        self,
        series: str,
        aggregation: str = "M",
        start: str | None = None,
        end: str | None = None,
    ) -> str:
        """
        This method fetches weekly, monthly, quarterly or yearly aggregates as CSV.

        A period that a bound cuts is left out. A week belongs to the year,
        quarter or month that holds its Thursday.

        Args:
            series: A SWEA series identifier.
            aggregation: ``W``, ``M`` (default), ``Q`` or ``Y``.
            start: First date or period.
            end: Last date or period.

        Returns:
            One row per period: average, min, max, ultimo and count.
        """
        with self._client() as client:
            frame = client.get_aggregates(
                str(series),
                str(aggregation),
                start=as_text(start),
                end=as_text(end),
            )
        return _csv(frame)

    def cross_rates(
        self, base: str, quote: str, start: str, end: str | None = None
    ) -> str:
        """
        This method fetches the cross rate of two currencies as CSV.

        Args:
            base: The series of the currency priced (``SEKUSDPMI``).
            quote: The series of the currency it is priced in (``SEKEURPMI``).
            start: First date or period.
            end: Last date or period.

        Returns:
            One row per date.
        """
        with self._client() as client:
            frame = client.get_cross_rates(
                str(base), str(quote), start=str(as_text(start)), end=as_text(end)
            )
        return _csv(frame)

    def calendar(self, start: str, end: str | None = None) -> str:
        """
        This method shows the Swedish banking-day calendar as CSV.

        Args:
            start: First date or period.
            end: Last date or period (today when omitted).

        Returns:
            One row per calendar day.
        """
        with self._client() as client:
            return _csv(client.calendar_days(str(as_text(start)), as_text(end)))

    # -- SWESTR and forecasts ----------------------------------------------

    def swestr(
        self,
        rate_id: str = "SWESTR",
        start: str | None = None,
        end: str | None = None,
        all_publications: bool = False,
    ) -> str:
        """
        This method fetches SWESTR, a compounded average or the index as CSV.

        Args:
            rate_id: ``SWESTR``, ``SWESTRAVG1W`` ... ``SWESTRAVG6M``,
                ``SWESTRINDEX`` or ``PRESWESTR`` (the 2021 test values).
            start: First date or period (default: all the rate's values).
            end: Last date or period.
            all_publications: Every publication of a day, not only the final.

        Returns:
            One row per date (or publication).
        """
        with self._client() as client:
            frame = client.get_swestr(
                str(rate_id),
                start=as_text(start),
                end=as_text(end),
                all_publications=all_publications,
            )
        return _csv(frame)

    def swestr_latest(self, rate_id: str = "SWESTR") -> str:
        """
        This method shows the latest SWESTR publication (or an average's, the index's).

        Args:
            rate_id: See ``swestr``.

        Returns:
            One CSV row.
        """
        with self._client() as client:
            return _csv(client.swestr_latest(str(rate_id)))

    def policy_rounds(self) -> list[str]:
        """
        This method lists the monetary policy rounds that have forecasts.

        Returns:
            The round names, one per line.
        """
        with self._client() as client:
            return client.policy_rounds()

    def forecast_series(self) -> str:
        """
        This method lists the Monetary Policy Report forecast series as CSV.

        Returns:
            One row per series, with its description and unit.
        """
        with self._client() as client:
            return _csv(client.forecast_series())

    def forecasts(self, *series: str, policy_round: str | None = None) -> str:
        """
        This method fetches forecasts and outcomes by policy round as CSV.

        Args:
            *series: Forecast series; all of them when omitted (large).
            policy_round: Only this round (``2026:3``).

        Returns:
            One row per series, round and date.
        """
        wanted = _codes(series) or None
        with self._client() as client:
            frame = client.get_forecasts(wanted, policy_round=as_text(policy_round))
        return _csv(frame)

    # -- files and incremental ---------------------------------------------

    def to_csv(
        self,
        output: str,
        *series: str,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a CSV file (``riksbank to-csv PATH SERIES...``).

        Args:
            output: Destination CSV path.
            *series: SWEA series identifiers.
            start: First date or period.
            end: Last date or period.
            wide: Pivot to one column per series.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_csv(
                output,
                _codes(series),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_excel(
        self,
        output: str,
        *series: str,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to an Excel workbook (``riksbank to-excel PATH SERIES...``).

        Args:
            output: Destination ``.xlsx`` path.
            *series: SWEA series identifiers.
            start: First date or period.
            end: Last date or period.
            wide: Pivot to one column per series.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_excel(
                output,
                _codes(series),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_parquet(
        self,
        output: str,
        *series: str,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a Parquet file (``riksbank to-parquet PATH SERIES...``).

        Args:
            output: Destination ``.parquet`` path.
            *series: SWEA series identifiers.
            start: First date or period.
            end: Last date or period.
            wide: Pivot to one column per series.

        Returns:
            A status line naming the file written.
        """
        with self._client() as client:
            path = client.to_parquet(
                output,
                _codes(series),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {path}"

    def update_csv(
        self,
        path: str,
        *series: str,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> str:
        """
        This method incrementally updates a tidy CSV in place.

        Args:
            path: The CSV to create or extend.
            *series: Series to refresh; defaults to those already in the file.
            lookback_days: Days before each series' last stored date that are
                re-checked.

        Returns:
            A status line with the number of observations added or revised.
        """
        wanted = _codes(series) or None
        days = _whole(lookback_days, "--lookback-days")
        with self._client() as client:
            changed = client.update_csv(path, wanted, lookback_days=days)
        return f"Added or revised {len(changed)} observations in {path}"

    def new_observations(self, existing: str, *series: str) -> str:
        """
        This method prints (as CSV) only the observations newer than those in a CSV.

        Args:
            existing: A CSV previously written by this library.
            *series: Series to check; defaults to those already in the file.

        Returns:
            The missing observations rendered as CSV text.
        """
        wanted = _codes(series) or None
        with self._client() as client:
            new_rows = client.new_observations(existing, wanted)
        return _csv(new_rows)


def main(argv: list[str] | None = None) -> Any:
    """
    This function is the entry point for the ``riksbank`` console script.

    Args:
        argv: Optional argument list; defaults to ``sys.argv`` when ``None``.
            Passing a list lets tests drive the CLI without touching argv.

    Returns:
        Whatever the invoked subcommand returns (also printed by Fire).

    Raises:
        SystemExit: With code 1 after printing a concise message for an expected
            error (service failure, call limit, network failure, unknown
            series, invalid arguments, an output path that cannot be written).
    """  # ruff: ignore[extraneous-docstring-exception] - raised by wrapkit's run
    set_parse_fns(RiksbankCLI, {"start": _bound, "end": _bound})
    return run(
        RiksbankCLI,
        name="riksbank",
        logger=_log,
        expected=(
            RiksbankError,
            QuotaExhausted,
            ValueError,
            requests.RequestException,
            OSError,
        ),
        argv=argv,
        bool_flags=_BOOL_FLAGS,
    )


def _utf8_pipes() -> None:
    """
    This function writes UTF-8 to stdout and stderr when they are pipes or files.

    On Windows, Python writes to a pipe or a file in the ANSI code page
    (cp1252), so Swedish text piped to another program or redirected to a
    file arrives garbled. An interactive console is left alone: Python
    already writes Unicode to it. The original streams are changed, as
    colorama (imported with colorlog) wraps ``sys.stdout`` on Windows and
    writes through to them.
    """
    for stream in (sys.__stdout__, sys.__stderr__):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def cli() -> None:
    """
    This function runs the ``riksbank`` console script (and ``python -m riksbank``).

    The console-script wrapper passes the entry point's return value to
    ``sys.exit``, which would print a command's output a second time, to
    stderr, and exit with status 1. Fire has already printed it, so it is
    dropped here and a successful command exits 0. Piped output is UTF-8.
    """
    _utf8_pipes()
    main()
