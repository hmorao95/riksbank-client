# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-26

### Fixed

These faults are in every release since 0.1.0. "Stored files" says how to
recognise a file made with one of them, and what to do with it.

- `update_csv` left a file with two names for one series, and often out of
  date order, once the Riksbank had renamed the series or the file was updated
  with another `lang`: only the rows of the look-back window took the new
  name, and rows were sorted by name before date. A last value, a lag or a
  growth rate taken in file order was then wrong, although no value was. Rows
  are now recognised by `series_code` and `date` alone and sorted by them, and
  every stored row of an updated series takes its current name (a warning in
  the log names the series). Rows that only changed name are no longer
  returned, or counted by `riksbank update-csv`, as added or changed.
  *Stored files:* a file is affected if a `series_code` in it has more than
  one `description`. Nothing needs to be fetched again: the next `update_csv`
  of that series gives it one name and restores the date order. Results
  computed from such a file in file order should be computed again.
- Weekly aggregates (`get_aggregates(..., "W")`, `riksbank aggregates
  --aggregation W`) lacked a week at either end when `start` or `end` was a
  year, quarter or month: the service leaves out a week that a bound cuts, and
  `start="2026"` was sent as 1 January 2026, so week 1 (from 29 December 2025)
  was missing without a message. Years downloaded one by one never returned
  the week at the turn. Such a bound now covers the ISO weeks whose Thursday
  it holds, so that parts add up without a gap or a repeat. A bound given as a
  day is sent as it is; a warning in the log names the week it cuts. Monthly,
  quarterly and yearly aggregates between periods were complete.
  *Stored files:* fetch again files of weekly aggregates that were downloaded
  with a `start` or an `end` inside a week, above all those joined from
  downloads by year, quarter or month. They skip a number in `period`, usually
  week 1 or the last week of a year, or begin or end one week short. The rows
  they do hold are right.
- `get_cross_rates`, `get_swestr` and `swestr_latest` returned an empty table
  for a mistyped identifier, and the command line exited with status 0. They
  now raise `SeriesNotFoundError`, and the command exits with status 1. Known
  identifiers without data in the range still give an empty table. The number
  of requests is unchanged, except that an empty answer for a cross rate reads
  the catalogue, once per client. *Stored files:* output redirected from such
  a command holds only a header line; run it again with the right identifier.
- `get_aggregates`, `get_cross_rates`, `get_swestr`, `swestr_latest` and
  `get_series_info` used only the first of several identifiers
  (`"SEKEURPMI,SEKUSDPMI"` or a list) and dropped the others without a word.
  They raise `ValueError` for more than one. *Stored files:* the result names
  its series, so a file that lacks one you asked for shows it; fetch the
  missing series with a call of its own.
- `get_swestr("PRESWESTR")` and `riksbank swestr PRESWESTR` were always empty
  without a `start`: the default, 1 September 2021, is the day after the last
  test value. They now start on 1 January 2021. The other rates still start on
  1 September 2021. *Stored files:* a file with the header only; fetch it
  again.
- With `wide=True` (and `--wide`) a requested series without a value in the
  range, such as a discontinued currency, had no column. It now has an empty
  one, in tables and in written files, and also when no series has a value.
  *Stored files:* a wide file lacks the column only if the series had no value
  in the range, so no value is missing from it.
- `get_forecasts` raised a bare `RiksbankHTTPError` [404] for an unknown
  series. It raises `SeriesNotFoundError`, as documented. With `policy_round`
  the service does not say whether the series or the round is unknown: the
  error stays a `RiksbankHTTPError` and its message names both.
- `to_csv`, `to_excel` and `to_parquet`, and their commands, replaced an
  existing file with a header when `start` was after `end`, such as two
  exchanged dates. They raise `ValueError` and leave the file alone.
  `get_observations` and `get_aggregates` still return an empty frame for such
  a range. *Stored files:* a file with the header only; fetch it again.
- On Windows, a table printed by the command line and redirected to a file
  (`riksbank series > series.csv`) had an empty line after every row. Files
  written by `to-csv` and `update-csv` are not concerned. *Stored files:*
  delete the empty lines, or run the command again.
- `--start 2026.10` was read as the number 2026.1, hence January 2026; `--end`
  likewise. Both now reach the client as typed, so `2026.10` is October. The
  form in the documentation, `2026-10`, was read correctly. *Stored files:*
  only those fetched with a month written with a dot and ending in 10.

### Changed

- `get_aggregates` asks for an `end` after today, such as `"2026"` during 2026,
  as today. The service leaves out a week, month, quarter or year that today
  cuts; whether it does so for a later `end` was not checked. *Stored files:*
  if a file was fetched with such an `end`, compare the `end` of its last row
  with the last banking day of that period. If it is earlier, the row holds
  only the days up to the download: fetch it again.

## [0.3.0] - 2026-12-24

### Fixed

- `get_forecasts(policy_round=...)`, and `riksbank forecasts --policy-round`,
  failed with `AttributeError: 'str' object has no attribute 'get'`: for one
  round the API sends that round alone instead of a list. The round's rows are
  now returned.
- `new_observations` failed with `RiksbankHTTPError` [400] "From date must be
  less than To date." when a series' value for today was already stored, and
  one such series failed the whole call. It now returns no rows for that
  series. `get_observations` and `get_aggregates` with a `start` after today
  and no `end` return an empty frame in the same way. "Today" is the day in
  Sweden, whatever the computer's time zone.

### Changed

- `update_csv` runs on wrapkit's shared update, `wrapkit.incremental.update_frame`,
  instead of chaining `select_new`, `upsert` and `write_frame` itself. What
  it adds, keeps and returns is unchanged (the per-series look-back, the key,
  `value`, `unit` and `description` compared for revisions, the row order and
  the file's bytes), but a stored file with other columns than the tidy shape
  (an extra column added by hand) now raises
  `wrapkit.incremental.SchemaChangeError`; the extra column used to be dropped
  silently when the file was rewritten.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`). Nothing changes for users of this package: 0.11 adds a shared update engine (`wrapkit.incremental.update_frame`) that a later release may use.
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client
  receives is now recorded with its time and hashes, and the client can record
  and replay snapshots; files written through `wrapkit.io.write_frame` are now
  the same bytes on every run and OS (CSV with `\n` line endings).
- The README's credit example and the fixtures' NOTICE.md now give the
  retrieval date with the source, as the Riksbank's open-data page asks
  ("Source: Sveriges Riksbank, SEKEURPMI, retrieved 2026-12-19").

## [0.2.0] - 2026-12-18

### Changed

- Require wrapkit 0.9 (`wrapkit>=0.9,<0.10`).
- Require wrapkit 0.8 (`wrapkit>=0.8,<0.9`).
- `RiksbankClient` is built on wrapkit's `BaseClient`, which now provides the
  session handling (`close`, `with`), the User-Agent, the timeout, the
  retries, the throttle, the `Ocp-Apim-Subscription-Key` header with the
  key's masking, and the opt-in cache. The constructor, methods, return
  values, exceptions and their messages, `repr`, the limits, the request log
  line and the CLI are unchanged. Small differences:
  - the client gains a `session` property and `user_agent` and `retries`
    attributes;
  - a transport error (`requests.ConnectionError`, ...) is re-raised as a
    copy of the same type, with any key masked and without the original
    chained to it;
  - cache files hold the whole answer in wrapkit's format under a key that
    includes the base URL, so answers cached by an earlier version are
    fetched once more; a cache hit is logged with its request line at
    DEBUG, as a request is, and the cache-hit line names the full URL
    instead of the path;
  - `base_url=""` falls back to the default URL.
- Require wrapkit 0.7 (`wrapkit>=0.7,<0.8`).
- Require wrapkit 0.6 (`wrapkit>=0.6,<0.7`), whose `write_frame`
  refuses Excel output to a `.xls` name instead of writing an `.xlsx`
  workbook under it.
- The documentation is published to GitHub Pages, at
  <https://hmorao95.github.io/riksbank-client/>: the Docs workflow deploys the
  site on pushes to `main` instead of keeping it as a run artifact.
- Code moved to the standard wrapper layout (`cli.py`, `client.py`,
  `exceptions.py`, `models.py`): the Fire CLI (`RiksbankCLI`, `main`, `cli`)
  moved from `riksbank/__main__.py` to `riksbank/cli.py`; `python -m riksbank`
  still works. The console script now targets `riksbank.cli:cli`. Public
  imports from `riksbank` are unchanged.
- Repository practices for contributors: pre-commit hooks are pinned to
  commit SHAs and now also check `pyproject.toml` (validate-pyproject),
  `uv.lock` (uv-lock) and the workflows (zizmor, actionlint,
  check-github-workflows); `.gitattributes` stores text with LF endings;
  `.editorconfig` and a pull request template were added; `CLAUDE.md` now
  only points to `AGENTS.md`, which gains "Writing for human readers" and
  "Code review" sections.
- Every import carries a comment on what the module uses it for, and every
  docstring summary starts with "This module", "This class", "This method" or
  "This function".

### Security

- The workflows' `actions/checkout` steps set `persist-credentials: false`,
  so the job token is not left in the checkout, and Dependabot waits until a
  release is 7 days old before proposing it (`cooldown`).

## [0.1.0] - 2026-12-11

### Added

- `RiksbankClient`, a typed wrapper over three Sveriges Riksbank APIs under
  `https://api.riksbank.se` (SWEA, SWESTR and Monetary Policy Data), with an
  English or Swedish catalogue (`lang="en"` or `"sv"`), usable as a context
  manager.
- SWEA catalogue: `get_series()`, `series_frame()`, `get_series_info()`,
  `search_series()` (every word must match), `get_groups()` and
  `groups_frame()` (the group tree, flattened).
- SWEA data: `get_latest()` and `latest_frame()`, `latest_by_group()`,
  `get_observations()` in the tidy shape shared with the author's other
  wrappers (`date`, `series_code`, `description`, `value`, `unit`), with
  `start` / `end` bounds, `wide=True` and `as_polars=True`;
  `get_aggregates()` (weekly to yearly), `get_cross_rates()` and
  `calendar_days()`.
- SWESTR: `get_swestr()` (the rate, its compounded averages and its index,
  optionally every publication) and `swestr_latest()`.
- Monetary policy forecasts: `policy_rounds()`, `forecast_series()` and
  `get_forecasts()` (every vintage, with an `is_forecast` flag).
- `to_csv()`, `to_excel()` and `to_parquet()`, written through
  `wrapkit.io.write_frame`; `update_csv()` (incremental, with a look-back) and
  `new_observations()`.
- The published call limits as throttles: anonymous 5 a minute and 1,000 a
  day (`ANONYMOUS_LIMIT`), with a free API key 200 a minute (`KEYED_LIMIT`).
  The key is read from `RIKSBANK_API_KEY`, sent in the
  `Ocp-Apim-Subscription-Key` header and masked in logs and errors.
- Optional on-disk cache (off by default; six hours) and retries with backoff.
- `RiksbankError`, `RiksbankHTTPError`, `RateLimitExceededError`,
  `BlockedError` and `SeriesNotFoundError`.
- The `riksbank` command line (python-fire): `series`, `search`, `groups`,
  `latest`, `latest-group`, `observations`, `aggregates`, `cross-rates`,
  `calendar`, `swestr`, `swestr-latest`, `policy-rounds`, `forecast-series`,
  `forecasts`, `to-csv`, `to-excel`, `to-parquet`, `update-csv`,
  `new-observations`, with `--lang`, `--log-level`, `--log-file`,
  `--requests-per-second`, `--cache-dir` and `--no-cache`.
- Network-free test suite, one opt-in live smoke test, Sphinx docs, CI, docs
  and release-triggered publish workflows.

[Unreleased]: https://github.com/hmorao95/riksbank-client/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/hmorao95/riksbank-client/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/hmorao95/riksbank-client/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/hmorao95/riksbank-client/compare/33ed59bf47bd...v0.2.0
[0.1.0]: https://github.com/hmorao95/riksbank-client/tree/33ed59bf47bd
