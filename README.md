# riksbank-client
*This project is independent and not affiliated with or endorsed by Sveriges Riksbank.*
*It was built to make research data extraction from Sveriges Riksbank less burdensome and more reproducible: every request is rate-limited, logged and recorded with its provenance.*

[![Tests](https://github.com/hmorao95/riksbank-client/actions/workflows/ci.yml/badge.svg)](https://github.com/hmorao95/riksbank-client/actions/workflows/ci.yml)
[![Docs](https://github.com/hmorao95/riksbank-client/actions/workflows/docs.yml/badge.svg)](https://github.com/hmorao95/riksbank-client/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/riksbank-client.svg)](https://pypi.org/project/riksbank-client/)
[![Downloads](https://static.pepy.tech/badge/riksbank-client/month)](https://pepy.tech/projects/riksbank-client)
[![GitHub release](https://img.shields.io/github/v/release/hmorao95/riksbank-client)](https://github.com/hmorao95/riksbank-client/releases)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://img.shields.io/badge/mypy-checked-2a6db2.svg)](https://mypy-lang.org/)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![zizmor](https://img.shields.io/badge/%F0%9F%8C%88-zizmor-white?labelColor=white)](https://zizmor.sh/)
![Keep a Changelog](https://img.shields.io/badge/changelog-Keep%20a%20Changelog-orange.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

A typed Python wrapper around the Sveriges Riksbank
[open APIs](https://developer.api.riksbank.se/).

The Riksbank, Sweden's central bank, publishes its interest rates and
exchange rates, the Swedish krona short-term rate (SWESTR) and the forecasts of
its Monetary Policy Reports through free REST APIs. This wrapper covers three of
them:

- **SWEA** (interest rates and exchange rates): the series catalogue
  (`get_series`, `series_frame`) with a word search (`search_series`), the
  group tree (`get_groups`), the latest value of a series or a whole group
  (`get_latest`, `latest_by_group`), observations of several series
  (`get_observations`), weekly to yearly aggregates (`get_aggregates`), cross
  rates (`get_cross_rates`) and the Swedish banking-day calendar
  (`calendar_days`).
- **SWESTR**: the rate with its percentiles and volumes, the compounded
  averages and the index (`get_swestr`, `swestr_latest`).
- **Monetary Policy Data**: the forecasts and outcomes of each policy round
  (`policy_rounds`, `forecast_series`, `get_forecasts`).

It also:

- Returns SWEA observations in the tidy long shape shared with the author's
  other API wrappers (`date`, `series_code`, `description`, `value`, `unit`),
  or a wide pivot, in pandas or polars.
- Exports to CSV, Excel or Parquet, and updates a CSV incrementally.
- Keeps to the Riksbank's published call limits, retries transient failures,
  and can cache answers on disk (off by default).
- Works anonymously, or with a free API key from the `RIKSBANK_API_KEY`
  environment variable for higher limits. The key is never logged.
- Is fully typed (strict `mypy` and `ty`, PEP 561 `py.typed`).

## Installation

Python 3.12 or newer is required.

```bash
uv add riksbank-client
# or
pip install riksbank-client
```

Try it: today's euro rate, then SWESTR this month.

```bash
riksbank latest SEKEURPMI
riksbank swestr --start 2026-12
```

## Usage

```python
from riksbank import RiksbankClient

# Use as a context manager so the HTTP session is closed for you.
with RiksbankClient() as client:
    # The catalogue, a search, the group tree.
    client.series_frame()
    client.search_series("government bond 10")
    client.groups_frame()

    # Latest values: some series, or a whole group (130: currencies vs SEK).
    client.latest_frame(["SEKEURPMI", "SECBREPOEFF"])
    client.latest_by_group(130)

    # Observations in the tidy shape, or one column per series.
    client.get_observations("SECBREPOEFF")  # the policy rate since 1994
    client.get_observations(["SEKEURPMI", "SEKUSDPMI"], start="2026-01", wide=True)

    # Monthly averages, a cross rate (US dollar in euros), banking days.
    client.get_aggregates("SEKEURPMI", "M", start="2026")
    client.get_cross_rates("SEKUSDPMI", "SEKEURPMI", start="2026-12-01")
    client.calendar_days("2026-12-01", "2026-12-31")

    # SWESTR, its one-month compounded average, the latest publication.
    client.get_swestr(start="2026-12-01")
    client.get_swestr("SWESTRAVG1M", start="2026-12-01")
    client.swestr_latest()

    # Monetary Policy Report forecasts: every vintage of GDP.
    client.get_forecasts("SEQGDPNAASA")

    # One-liners to files.
    client.to_csv("rates.csv", ["SEKEURPMI", "SECBREPOEFF"], start="2020")
    client.to_excel("rates.xlsx", "SEKEURPMI", start="2026")
    client.to_parquet("rates.parquet", "SEKEURPMI")
```

What the options mean:

- `series_ids` accepts one identifier (`"SEKEURPMI"`), a comma-separated
  string or a list. Identifiers are case-insensitive (sent upper-case).
  Methods that take `series_id`, `rate_id`, or `base` and `quote_series` work
  on one identifier each and refuse several with a `ValueError`.
- `start` and `end` take a date or a period: `"2020"`, `"2020-Q2"`,
  `"2020-06"`, `"2020-06-15"`. A period covers all of it, so `end="2024"`
  keeps all of 2024. Without `start`, observations start at the series' first
  date; without `end`, they run to the latest.
- With a `start` after the `end`, `get_observations` and `get_aggregates`
  return an empty table; `to_csv`, `to_excel` and `to_parquet` raise
  `ValueError`, so that a good file is not emptied.
- Aggregates cover whole weeks, months, quarters or years: the service leaves
  out one that is still running or that `start` or `end` cuts. A week belongs
  to the year, quarter or month that holds its Thursday (ISO 8601), so
  `get_aggregates("SEKEURPMI", "W", start="2026")` begins with week 1 of 2026,
  from 29 December 2025. A day is taken as given: `start="2026-01-01"` loses
  that week, with a warning in the log. An `end` after today counts as today.
- `lang` selects the language of the SWEA catalogue and group names, `"en"`
  (default) or `"sv"`.

### How many requests

Each SWEA series takes one request; `get_observations`, `get_aggregates` and
`update_csv` also read the catalogue once per client (one request, kept in
memory for the client's life) for the descriptions and first dates. Without a
key the limit is 5 requests a minute, so the client waits 12 s between them:
two series cost three requests, about half a minute. `latest_by_group` gets a
whole group in one request. `get_cross_rates` takes one request; it reads the
catalogue only when the answer is empty, to tell a mistyped identifier from a
range without values.

## Tidy output

`get_observations()` returns one row per series and date:

| Column | Content |
|---|---|
| `date` | `datetime64[ns]`, the observation date (banking days for daily series) |
| `series_code` | The SWEA series identifier (string) |
| `description` | The series' mid description, for example `EUR Euroland, euro` (string, in the client's language) |
| `value` | `float64` |
| `unit` | Always `<NA>`: the API states no units (see "Units" below) |

Rows are sorted by `series_code`, then `date`. `wide=True` gives `date` plus
one column per requested series, in alphabetical order; the column is empty
when the series has no value in the range. `as_polars=True` returns a
`polars.DataFrame` (install the `polars` extra:
`pip install "riksbank-client[polars]"`).

**Units.** The catalogue has no unit field. Interest rates are in percent.
Exchange rates (`SEK<XXX>PMI`) are Swedish kronor per one unit of the
currency: on 11 December 2026 `SEKEURPMI` was 11.2785 and `SEKJPYPMI` 0.06466 (SEK per
yen). Indices (KIX, TCW) are index points.

The other methods return plain frames whose columns are listed in their
docstrings: for example `get_aggregates` gives `year`, `period`, `start`,
`end`, `average`, `min`, `max`, `ultimo` (the last banking day's value) and
`observation_count`, and `get_forecasts` gives `series_code`,
`policy_round`, `forecast_cutoff_date`, `date`, `value` and `is_forecast`
(the date is after the round's cut-off).

## Finding series

`series_frame()` lists the about 120 SWEA series with their group, source,
first and last dates, and whether they are discontinued; `search_series()`
keeps the rows where every word of the query appears in the identifier,
descriptions or source. `groups_frame()` gives the group tree (key rates,
currencies against the krona, market rates, ...). The SWESTR identifiers are in
`riksbank.client.SWESTR_IDS`, and `forecast_series()` lists the forecast series.

## Incremental updates

`update_csv()` keeps a tidy CSV current. The first run writes the full history;
later runs fetch, per series, the observations from `lookback_days` (30 by
default) before the last stored date, append new dates and overwrite changed
values. Older history is kept as stored; series not yet in the file are added
in full; if nothing changed, the file is not touched. The update is wrapkit's
`update_frame`, so the same data gives the same bytes on every run. A stored
file with other columns than the tidy shape raises
`wrapkit.incremental.SchemaChangeError` instead of losing them.

A row is known by its `series_code` and `date`; `description` is a label that
the Riksbank changes now and then (the policy rate was called the repo rate
until June 2022). When a series has another name than in the file, or the file
was written with another `lang`, the update gives the current name to every
stored row of the series it updates and logs a warning that names the series.
Rows that only changed name are not among the rows it returns. Series left out
of the update keep their stored name.

```python
client = RiksbankClient()
client.update_csv("rates.csv", ["SEKEURPMI", "SECBREPOEFF"])  # first run
changed = client.update_csv("rates.csv")  # later: the rows added or changed
```

`new_observations(existing)` returns only the rows newer than each series' last
date in `existing` (a tidy DataFrame or a CSV written by this library), under
the series' current names.

## Cache

There is no cache by default: every call asks the service, so you always get
the Riksbank's current data. To keep answers on disk for six hours
(`cache_ttl=6 * 3600`), pass a folder with `cache_dir="..."` (CLI
`--cache-dir`), or `cache_dir=wrapkit.cache.DEFAULT_CACHE_DIR` for
`~/.cache/riksbank`. Only successful answers are stored, unaltered; the API key
is never stored.

## Request limits and the API key

The Riksbank's
[FAQ](https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/retrieving-interest-rates-and-exchange-rates-via-api/faq--the-api-for-interest-rates-and-exchange-rates/)
(read 11 December 2026) sets the limits per IP address:

| Access | Limit | What the client does |
|---|---|---|
| Anonymous | 5 calls a minute, at most 1,000 a day | one request every 12 s; refuses a 1,001st request within 24 hours with `wrapkit.http.QuotaExhausted` |
| Free API key | 200 calls a minute, at most 30,000 a week | one request every 0.3 s (the weekly ceiling is not counted) |

The SWEA "observations per group" requests are limited to 5 a minute even with
a key; this client does not use them. The SWESTR API documents the same 5 a
minute for public access.

To get a key, register on the [developer portal](https://developer.api.riksbank.se/),
subscribe to a product and copy the primary key from your profile. Then:

```bash
export RIKSBANK_API_KEY=...   # PowerShell: $env:RIKSBANK_API_KEY = "..."
```

or pass `RiksbankClient(api_key="...")`; `api_key=""` forces anonymous use. The
key travels in the `Ocp-Apim-Subscription-Key` header, never in the URL, and is
masked in log records and error messages. The CLI only reads it from the
environment, so it stays out of your shell history.

All clients in one Python process share the budget (anonymous and keyed calls
are counted apart); the daily count is kept in wrapkit's small ledger file
under `~/.cache/wrapkit/rate_limits`, so it survives restarts. Separate
processes running at once are not coordinated. Failed requests (HTTP 429 and
5xx, dropped connections) are retried up to four times with a growing pause; a
numeric `Retry-After` is waited out in full, up to two minutes. A refusal that
persists raises `riksbank.RateLimitExceededError`. To go slower, pass a lower
rate (`RiksbankClient(requests_per_second=0.05)`); a faster rate than the limit
raises `wrapkit.http.RateLimitError` (a `ValueError`).

## Command line

The CLI is generated from the library with
[python-fire](https://github.com/google/python-fire). Run `riksbank --help` to
see every subcommand (`python -m riksbank` works too; inside a uv project,
prefix with `uv run`). Tables print as CSV.

```bash
# Catalogue
riksbank series
riksbank series --group 130
riksbank search "government bond 10" --open-only
riksbank groups

# Latest values
riksbank latest SEKEURPMI SECBREPOEFF
riksbank latest-group 130

# Observations, aggregates, cross rates, calendar
riksbank observations SEKEURPMI SEKUSDPMI --start 2026-01 --wide
riksbank aggregates SEKEURPMI --aggregation Q --start 2020
riksbank cross-rates SEKUSDPMI SEKEURPMI --start 2026-12-01
riksbank calendar 2026-12-01 2026-12-31

# SWESTR and forecasts
riksbank swestr --start 2026-12-01
riksbank swestr SWESTRAVG3M --start 2026-12-01
riksbank swestr-latest
riksbank policy-rounds
riksbank forecast-series
riksbank forecasts SEQGDPNAASA --policy-round 2026:3

# Files and incremental updates
riksbank to-csv rates.csv SEKEURPMI SECBREPOEFF --start 2020
riksbank to-excel rates.xlsx SEKEURPMI
riksbank to-parquet rates.parquet SEKEURPMI
riksbank update-csv rates.csv
riksbank new-observations rates.csv

# Swedish names, progress on stderr and a full debug log
riksbank --lang sv series --log-level info --log-file riksbank.log
```

An unknown series, a service error, a used-up limit or an invalid argument
prints a one-line `Error: ...` message and exits with status 1; the traceback
goes to the log.

## Logging

The library logs to the `riksbank` logger and stays silent until you attach a
handler: each request (its path, HTTP status and time), cache hits and each
series parsed at `DEBUG`, one summary per fetch, export or update at `INFO`.

```python
import logging

logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("riksbank").setLevel(logging.INFO)
```

## Errors

Every package error derives from `riksbank.RiksbankError`. An unknown series
raises `riksbank.SeriesNotFoundError` (with the identifiers in `.codes`); a call
over the limit raises `riksbank.RateLimitExceededError`; any other refused
request raises `riksbank.RiksbankHTTPError` (with `status_code`, `url` and the
service's message in `detail`). With a `policy_round`, `get_forecasts` raises
that error for an unknown series too: the service does not tell it from an
unknown round, and the message names both. An HTML page where data was expected
(a gateway or bot-protection page) raises `riksbank.BlockedError`; the client
does not try to get past it.

## Documentation

A Sphinx site (installation, usage guide, API reference, glossary and
changelog) lives in `docs/`. Build it with
`uv run --group docs sphinx-build docs docs/_build/html`, then open
`docs/_build/html/index.html`. CI builds it on every push and pull request,
with warnings as errors and publishes it to
<https://hmorao95.github.io/riksbank-client/> from `main`.

## Development

See AGENTS.md for the conventions and the full quality gate, which CI runs on
every push and pull request:

```bash
uv sync                                                 # .venv with the dev + typing groups
uv run ruff check .                                     # lint
uv run ruff format --check .                            # formatting
uv run codespell src tests docs README.md CHANGELOG.md  # spelling
uv run deptry src                                       # dependency hygiene
uv run interrogate -c pyproject.toml src tests          # docstring coverage >= 95%
uv run mypy                                             # strict type checking
uv run ty check                                         # second type checker
uv run pytest                                           # tests + coverage >= 95%
uv run --group docs sphinx-build -W -b html docs docs/_build/html  # docs site
```

The tests never touch the network: they stub HTTP with
[`responses`](https://github.com/getsentry/responses) and serve small answers
kept in `tests/fixtures` (see its `NOTICE.md`). One live smoke test (two
requests) runs only on request: `uv run pytest -m live`.

In a clone, `uv sync` uses Python 3.12, set in `.python-version`.

## Citation

If you use this package, please cite it (see CITATION.cff):

> Morão, H. (2026). *riksbank-client* (version 0.3.0). https://github.com/hmorao95/riksbank-client

Please also credit the underlying data source, with the date you retrieved
the data: for example "Source: Sveriges Riksbank, SEKEURPMI, retrieved
2026-12-19".

## Data and terms

The MIT License covers this code only, not the data. The data come from
Sveriges Riksbank. Its
[API FAQ](https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/retrieving-interest-rates-and-exchange-rates-via-api/faq--the-api-for-interest-rates-and-exchange-rates/)
(read 11 December 2026) says the API is free of charge and the data may be
freely adapted and used without any particular permission or agreement; when
you publish the statistics you must state Sveriges Riksbank as the source
("Source: Sveriges Riksbank"), but not for figures you have processed yourself.
The Riksbank's
[open-data page](https://www.riksbank.se/en-gb/about-the-riksbank/about-the-website/open-data--information-available-for-re-use/)
(updated 20 January 2026, read 19 December 2026) asks you to give the date
as well as the source, for example "Source: Sveriges Riksbank, SEKEURPMI,
retrieved 2026-12-19".
The API may not be used to spread malware. The exchange rates are indicative,
published for information, and should not be used for transactions; the
Riksbank disclaims liability for errors, later changes in values and
interruptions of the API.

SWESTR has its own
[conditions for use and re-publication](https://www.riksbank.se/en-gb/statistics/swestr/conditions-for-use-and-re-publishing/):
it is free, with no licence fee; a re-publisher must make clear that the
Riksbank is the administrator of SWESTR and the source of the information, and
state the Riksbank's conditions; processed data must not be presented so that
it can be confused with the Riksbank's, and no service may be presented as an
official cooperation or partnership with the Riksbank.

**Third-party series.** Many SWEA series are not the Riksbank's own: the
catalogue's `source` field names Refinitiv (STIBOR, government and mortgage
bonds, international rates), Nasdaq (discontinued currencies, commercial
paper), the BIS, the IMF and the National Institute of Economic Research. The
Riksbank's statement covers its own statistics; check the producer's terms
before redistributing such series. `series_frame()` and `SeriesInfo.source`
show the source of each.

The package ships no data; the test fixtures are a few short Riksbank-produced
answers and some made-up ones, kept for the tests and left out of the
published package (see `tests/fixtures/NOTICE.md`). Not affiliated with or
endorsed by Sveriges Riksbank.
