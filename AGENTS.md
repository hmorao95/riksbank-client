# Agent guide

Instructions for AI coding agents working in this repository. Human contributors
may find it useful too.

## What this is

`riksbank-client` (import name `riksbank`, command `riksbank`) is a small,
typed Python wrapper around three of the Sveriges Riksbank's open APIs under
`https://api.riksbank.se` (documented on the developer portal,
<https://developer.api.riksbank.se/>): SWEA (interest and exchange rates),
SWESTR (the krona short-term rate) and Monetary Policy Data (forecasts). The
client returns typed models and DataFrames (the SWEA observations in the tidy
long shape shared with the author's other wrappers), with date bounds, a wide
pivot, CSV/Excel/Parquet export, incremental updates, an opt-in on-disk cache,
an optional API key and a python-fire CLI.

Layout:

- `src/riksbank/`: the package.
  - `client.py`: `RiksbankClient`, a subclass of wrapkit's `BaseClient`
    (which brings the session, `close` and `with`, the User-Agent, timeout,
    retries, the throttle, the key header and its masking, and the opt-in
    cache), with the Riksbank's own parts declared as settings and hooks
    (`_rate_limit`, `_throttle_key`, `_repr_fields`, `_announce`, `_check`,
    `_cacheable`), the `_get` choke point, plus the frame, bound and
    incremental helpers.
  - `models.py`: frozen dataclasses `SeriesInfo`, `Group`,
    `LatestObservation` and the date parser `api_date`.
  - `exceptions.py`: `RiksbankError` and its subclasses.
  - `cli.py`: the Fire CLI (`RiksbankCLI`; `main`, which returns the
    command's value for callers and tests; `cli`, the console-script entry
    point, which returns `None` so a successful command exits 0 and switches
    redirected stdout/stderr to UTF-8).
  - `__main__.py`: only calls `riksbank.cli.cli`, so `python -m riksbank`
    works.
  - `__init__.py`: re-exports the public API; `py.typed` marks it typed.
- `tests/`: network-mocked pytest suite; `tests/fixtures/` holds trimmed real
  answers and made-up ones (`tests/fixtures/NOTICE.md` says which).
  `tests/test_live.py` is the one live smoke test, deselected by default.
- `docs/`: the Sphinx site (built in CI, published to GitHub Pages).
- `examples/`: runnable examples (they call the live APIs).

Shared plumbing comes from [`wrapkit`](https://github.com/hmorao95/wrapkit),
from PyPI (`wrapkit>=0.11,<0.12` in `pyproject.toml`): the client base class
(`wrapkit.client.BaseClient`), the package logger, CLI
logging and key redaction (`RedactFilter`), the CLI runner (`wrapkit.cli.run`)
and `as_text`, the disk cache, retries and the throttle (`RateLimit`, with its
daily ledger), the User-Agent, the tidy shape's column order/dtypes/sort,
period bounds (`period_start`/`period_end`), polars conversion, the
incremental helpers (`read_existing`, `select_new`, `upsert`) and every file
write (`wrapkit.io.write_frame`; write files only through it). Fix shared bugs
there, release it to PyPI, then raise the bound here. These stay here: request
building, the choice of limit by key, response parsing and the error mapping.

## Setup

Managed with [uv](https://docs.astral.sh/uv/). One command:

```bash
uv sync
```

`.python-version` pins the local environment to Python 3.12, the minimum
supported version. CI sets `UV_PYTHON` for each job (3.12 for the checks,
3.12 and 3.13 for the tests). Keep that variable.

On Windows, deep checkout paths break mypy and deptry ("filename too long"):
run `git config core.longpaths true`, and if needed point uv at a short
environment path with `UV_PROJECT_ENVIRONMENT`.

Run anything through `uv run`:

```bash
uv run riksbank latest SEKEURPMI
uv run python -m riksbank --help
```

No secret is needed: the APIs work anonymously (5 calls a minute). An optional
free key is read from `RIKSBANK_API_KEY`. The tests never need one and clear
the variable.

## Quality gate (must pass before every commit)

CI runs exactly these; run them locally first:

```bash
uv run ruff check .
uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests         # docstring coverage >= 95%
uv run mypy                                             # strict
uv run ty check
uv run pytest                                           # also checks pyproject == CITATION == README
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html   # docs build, warnings are errors
uv lock --check
```

`uv run pytest` also enforces test coverage >= 95% (`fail_under` in
`[tool.coverage.report]`). The docs build runs in its own workflow
(`.github/workflows/docs.yml`). `docs/usage.md` mirrors the README from "Usage"
to "Errors": keep them in step when a feature changes.

`uvx pre-commit run --all-files` runs the same tools as hooks (install them
once with `uvx pre-commit install`), plus checks of `pyproject.toml`
(`validate-pyproject`), of `uv.lock` (`uv-lock`) and of the workflows
(`zizmor`, `actionlint`, `check-github-workflows`). Every hook is pinned to a
commit SHA; keep the ruff and codespell hooks at the versions in `uv.lock`.

Do not weaken the gate to make it pass. Fix the code, or if a rule is genuinely
wrong for a case, add a narrowly-scoped ignore with a comment explaining why.

## Conventions

- **Docstrings**: Google style: a summary line, an explanatory paragraph where
  useful, then `Args:` / `Returns:` / `Raises:`. `interrogate` and the ruff
  `D`/`DOC` rules enforce this. Comment non-obvious lines.
- **Typing**: `mypy --strict` and `ty check` must pass; annotate everything.
  `from __future__ import annotations` is on.
- **Exceptions**: assign the message to a `msg` variable, then `raise` (ruff
  `EM`). Package errors derive from `RiksbankError`: an unknown series is
  `SeriesNotFoundError`, a refused call limit `RateLimitExceededError`, any
  other refused request `RiksbankHTTPError`, an HTML page instead of data
  `BlockedError`; a malformed success answer is a `ValueError`.
- **HTTP**: every request goes through the single `RiksbankClient._get` choke
  point, which adds `Accept` and calls `BaseClient._send`: cache lookup,
  retries with the shared `Throttle` and `RETRY_POLICY`, the User-Agent
  (`force_user_agent`: even through a caller's session) and the key header
  (`key_header`), then `RiksbankClient._check` (error mapping and the HTML
  check; 204 and 404 pass), then the cache store, which `_cacheable` limits
  to JSON answers with data. `_get` turns 204 (and a SWESTR 404) into
  `None`. `_announce` logs the URL-encoded query. Path segments are quoted
  with `_segment`.
- **Rate limits**: `ANONYMOUS_LIMIT` (`per_minute=5, per_day=1000`) and
  `KEYED_LIMIT` (`per_minute=200`) quote the FAQ. `_rate_limit` picks one by
  the key, and keyed and anonymous throttles use different keys
  (`_throttle_key`: `api.riksbank.se`, `api.riksbank.se-key`). Do not loosen
  them without a newer published limit.
- **Cache**: off by default (`cache_dir=None`, the owner's choice). A caller
  opts in with a folder or wrapkit's `DEFAULT_CACHE_DIR`
  (`~/.cache/riksbank`); six-hour TTL, whole answers stored in wrapkit's
  format. Keep the default off. (wrapkit's daily request ledger is not a response cache.)
- **Secrets**: the API key comes from the argument or `RIKSBANK_API_KEY`,
  travels only in the `Ocp-Apim-Subscription-Key` header, is registered with
  the package logger's `RedactFilter` (by `BaseClient`; `key_params` adds
  `subscription-key`), is redacted from error messages and never
  appears in `repr`, the cache or the CLI flags. Never commit, log or cache it.
- **Line length**: formatter targets 88; `E501` allows up to 150.
- **Imports**: fire is imported lazily (inside wrapkit's `run`) on purpose.

## Writing for human readers

- Comments, docstrings, docs, changelog entries, commit messages and PR
  descriptions are read later by people who were not in the session that
  wrote them. Write for them.
- Base public text on the final code and on facts you checked. Start with the
  behaviour a user sees or the problem being fixed, then the implementation,
  and use the real names of functions, files and parameters.
- Leave out rejected approaches, intermediate edits, tool use, commands run
  locally, branch or draft status and session history, unless the reader
  needs them to understand the change.
- In a PR description, say what changed and why, plus what a reviewer must
  know that CI cannot show (a live API run, a decision about the data terms).
  Do not list the checks CI already runs.
- Keep existing comments that are still useful; change them only when the
  code change makes them wrong.
- Before finishing, reread every text you changed as a reader without the
  session's context would.

## Code review

- Be thorough: report bugs, regressions, weak or missing tests, unclear code,
  needless complexity and departures from this guide.
- Number the findings, order them by severity, cite the file and line, and
  mark each one blocking or non-blocking.
- Review the change, not the repository: do not report unrelated issues that
  were already there. Rules meant for agents' workflow do not apply to human
  authors.

## API, as found (verified 2026-12-11)

Sources: the OpenAPI documents the developer portal serves
(`https://developer.api.riksbank.se/developer/apis/{swea-api,tora-api,monetary-policy-data}?export=true&format=openapi%2Bjson&api-version=2022-04-01-preview`;
the portal's own pages are a JavaScript app), the
[FAQ](https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/retrieving-interest-rates-and-exchange-rates-via-api/faq--the-api-for-interest-rates-and-exchange-rates/),
and nine live requests on 2026-12-11. The portal lists two more APIs this
client does not wrap: Holdings (`/holdings`, the Riksbank's securities) and
Turnover Statistics (`/turnover-statistics`). All five say
`subscriptionRequired: false`.

**Limits and key.** Anonymous: "5 calls per minute and max 1000 calls per
day" per IP. With a key: "200 times per minute with a ceiling of 30,000 calls
per week", except the two SWEA "Observations per groupid" requests, which the
spec limits to five a minute. The SWESTR spec says public access is "limited
to 5 requests per minute". The key goes in the `Ocp-Apim-Subscription-Key`
header (or `?subscription-key=`). The answers carry no rate-limit headers.
The throttle status was not provoked; Azure API Management (the gateway)
normally answers 429 `{"statusCode": 429, "message": "Rate limit is exceeded.
Try again in N seconds."}` with `Retry-After`, and 403 "Out of call volume
quota" for a used-up quota. `_raise_for_error` maps both, unverified.

**SWEA** (`/swea/v1`). JSON, `application/json; charset=utf-8`, not
gzip-encoded, chunked. Dates in paths are `YYYY-MM-DD`; a missing `{to}`
means today.

- `Series` (`?language=en|sv`): a list of `{seriesId, source,
  shortDescription, midDescription, longDescription, groupId,
  observationMaxDate, observationMinDate, seriesClosed}`; 117 series on
  2026-12-11 (40 closed). Sources: Sveriges Riksbank 39, Refinitiv 50,
  Nasdaq 24, BIS 2, IMF 1, NIER 1. No unit field. `Series/{id}`,
  `Series/ByGroup/{groupId}` and `Series/ExchangeRateSeries` have the same
  shape.
- `Groups` (`?language=`): one root object `{groupId, name, description,
  childGroups: [...]}`, nested (root 1 → 11 Exchange rates → 130 Currencies
  against Swedish kronor, ...). Descriptions can hold `\r\n`.
- `Observations/{id}/{from}[/{to}]`: a list of `{date, value}`, oldest first,
  banking days only. An open range (no `{to}`) that starts after today answers
  HTTP 400 "From date must be less than To date." and one that starts today
  with no value yet HTTP 204 (live, 2026-12-23); the client asks nothing for a
  range that starts after today in Stockholm.
  `Observations/Latest/{id}`: one `{date, value}`.
  `Observations/Latest/ByGroup/{groupId}`: a list of `{date, value,
  seriesId}` (53 rows for group 130, closed currencies included with their
  last date). Identifiers are case-insensitive (the FAQ writes
  `seknokpmi`).
- An unknown series answers **HTTP 204 with an empty body**, not 404. The
  client checks identifiers against the catalogue before asking for
  observations, and treats 204 from `Observations/Latest` as unknown. A cross
  rate answers 204 too (live, 2026-12-25), and so does a known pair without
  data: `get_cross_rates` reads the catalogue only then, so a good call stays
  one request.
- `ObservationAggregates/{id}/{W|M|Q|Y}/{from}[/{to}]`: `{year, seqNr, from,
  to, average, min, max, ultimo, observationCount}`; a period still running
  is left out (on 2026-12-11, monthly from 2026-09-01 gave September to
  November), and so is one that a bound cuts: weekly from 2026-01-01 to
  2026-01-14 gave week 2 alone, from 2025-12-15 to 2026-01-18 weeks 51 to 3,
  with week 1 of 2026 from 2025-12-29 to 2026-01-02 (live, 2026-12-25). Weeks
  carry the ISO year and number, so the client asks for whole ISO weeks when a
  bound is a year, quarter or month (`_first_week`, `_last_week`). A week is
  whole when the range ends on its Friday (to 2026-01-02: week 1 with the same
  values), and an end after today is accepted: to 2027-01-03 gave weeks up to
  52, without week 53, which had no values yet (live, 2026-12-26, a Saturday).
  Whether such an end returns a period that is still running was not seen, so
  the client asks to today at most.
- `CrossRates/{id1}/{id2}/{from}[/{to}]`: `{date, value}`, the price of
  currency 1 in currency 2 (`SEKUSDPMI/SEKEURPMI` was 0.92421 euros per
  dollar on 2026-12-11, 10.42375 / 11.2785). `CrossRateAggregates/...` exists; not wrapped.
- `CalendarDays/{from}[/{to}]`: `{calendarDate, swedishBankday, weekYear,
  weekNumber, quarterNumber, ultimo}`; the spec says future dates stop at
  today + 365 days. Shape from the spec, not called live.
- A bad request answers 400 with a problem object `{type, title, status,
  detail, instance}` (from the spec).
- Exchange rates are SEK per one unit (`SEKJPYPMI` 0.06466 on 2026-12-11);
  the group description says they are published daily at 16:15.

**SWESTR** (`/swestr/v1`). `{id}?fromDate=&toDate=` (the final value per day),
`all/{id}` (every publication), `latest/{id}`, `avg/{id}` and
`avg/latest/{id}` for `SWESTRAVG1W|1M|2M|3M|6M`, `index/{id}` and
`index/latest/{id}` for `SWESTRINDEX`; `PRESWESTR` holds the 2021 test
values, the last one of 2021-08-31 (live, 2026-12-25). Rates are `{rate, date,
pctl12_5, pctl87_5, volume, alternativeCalculation,
alternativeCalculationReason, publicationTime, republication,
numberOfTransactions, numberOfAgents}`; averages `{rate, date, startDate,
publicationTime, republication}`; the index `{value, date,
publicationTime, republication}`. Nothing found is HTTP 404 without a body,
for an unknown identifier too (live, 2026-12-25), so the client raises
`SeriesNotFoundError` on a 404 for an identifier outside `SWESTR_IDS`. Live:
`SWESTR?fromDate=2021-09-01` gave 1,329 rows from 2021-09-01 to 2026-12-10
(the value for a day is published the next banking day).

**Monetary Policy Data** (`/monetary_policy_data/v1`). `forecasts/policy_rounds`
→ `{"data": ["2026:3", ...]}`; `forecasts/series_ids` → `{"data": [{series_id,
metadata: {decimals, start_date, description, source_agency, unit, note}}]}`;
`forecasts?series=&policy_round_name=` → `{"data": [{external_id, metadata,
vintages: [{metadata: {forecast_cutoff_date, policy_round,
policy_round_end_dtm}, observations: [{dt, value}]}]}]}`. The answer is a
static blob (headers `x-ms-access-tier`, **no Content-Type**); for
`SEQGDPNAASA` it was 986 kB, 60 vintages from 2015:1 to 2026:3, outcomes
and forecasts in one list per vintage (dates after the cut-off are
forecasts). With `policy_round_name`, `vintages` is that one round's object,
not a list (live, 2026-12-23). Without `series` every series comes back: large.
An unknown series, and a known series with an unknown round, answer HTTP 404
without a body (live, 2026-12-25), so only a request without a round tells
that the series is unknown.

## Tests

- Never hit the network. Register routes with `responses` through
  `tests/conftest.py`'s `add_route` (full URL, optional exact query) and
  `add_catalogue`; unregistered URLs fail the test.
- A test that needs another answer edits a `load()`ed fixture in memory.
  New fixtures: trim a real answer of a Riksbank-produced series, or make one
  up in the spec's shape, and record which in `tests/fixtures/NOTICE.md`.
  Never commit data of third-party series (Refinitiv, Nasdaq, ...).
- CLI tests drive `riksbank.cli.main([...])` with an argv list.
- `tests/conftest.py` loads `wrapkit.testing` (`pytest_plugins`); its
  autouse fixtures turn on `wrapkit_sleeps` (sleeps recorded, not slept; the
  clock moves only by them; the `sleeps` fixture returns them),
  `wrapkit_fresh_throttles` (fresh throttle history, daily ledgers in the
  test's folder) and `isolated_home` (the default cache under a temporary
  home), and clear `RIKSBANK_API_KEY`; `cli_logger_fixture` undoes any CLI
  logging setup after each test.
- `uv run pytest -m live` runs the live smoke test (two requests).
  Any other live check: at most a few requests, 15 s or more apart
  (anonymous use allows 5 calls a minute).
- Add tests for every new behavior; keep coverage healthy.

## Dependencies

- Add runtime deps with `uv add <pkg>`; dev/typing deps go in the `dev`/`typing`
  groups in `pyproject.toml`.
- A dependency used only at runtime by pandas (e.g. `pyarrow`) must be added to
  `[tool.deptry.per_rule_ignores] DEP002`, since it is not imported directly.

## Citation and data terms

Keep `CITATION.cff` and the README citation in step with each release (the
author e-mail is the GitHub no-reply address), and keep the README "Data and
terms" section true: the MIT License covers the code only; the Riksbank's
terms (free reuse, "Source: Sveriges Riksbank" when publishing its
statistics, SWESTR's re-publication conditions, the third-party series) are
stated; no data is shipped in the package (the sdist and wheel leave `tests/`
out).

## Git and releases

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), open a PR, and squash-merge
  once CI is green. Reference issues with `Closes #N`.
- **Commit as the repo owner.** Do not skip hooks or bypass signing.
- **Releasing** (SemVer): after merging to `main`,
  1. move the `[Unreleased]` changelog items under a new `## [X.Y.Z] - <date>`
     section and update the compare links at the bottom;
  2. bump the version in **`pyproject.toml`**, **`CITATION.cff`** (`version` and
     `date-released`), **`src/riksbank/__init__.py`** (`__version__`), the
     README citation line, and **`uv.lock`** (`uv lock`);
  3. commit, push, wait for CI;
  4. `git tag -a vX.Y.Z` and `gh release create vX.Y.Z`.
- Releases publish to PyPI as `riksbank-client`: publishing a GitHub release
  runs `.github/workflows/publish.yml` (there is no manual trigger), which
  checks that the tag, `pyproject`, `CITATION` and `__version__` agree, then
  runs `uv build` and `uv publish` through PyPI Trusted Publishing (needs the
  Trusted Publisher and the `pypi` environment). Actions are pinned to commit
  SHAs; Dependabot keeps them current.
