"""
This module provides the HTTP client for the Sveriges Riksbank open APIs.

The public entry point is :class:`RiksbankClient`. It wraps three APIs under
``https://api.riksbank.se``:

- **SWEA** (``/swea/v1``): interest rates and exchange rates: the series
  catalogue and its groups, observations, the latest observation, monthly
  and other aggregates, cross rates and the Swedish banking-day calendar.
- **SWESTR** (``/swestr/v1``): the Swedish krona short-term rate, its
  compounded averages and its index.
- **Monetary Policy Data** (``/monetary_policy_data/v1``): the forecasts and
  outcomes of each Monetary Policy Report, by policy round.

It returns typed models or :class:`pandas.DataFrame` objects (the SWEA
observations in the tidy shape shared with the author's other wrappers).
"""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For dates and day offsets
from pathlib import Path  # For the export file paths
from typing import (
    TYPE_CHECKING,  # For imports needed only by the type checker
    Any,  # For untyped JSON values
    Literal,  # For the frame shape options
    NoReturn,  # For the helper that always raises
    overload,  # For the typed observation overloads
    override,  # For marking BaseClient hook overrides
)
from urllib.parse import (
    quote,  # For encoding path segments
    urlencode,  # For encoding the logged query
    urlsplit,  # For the host the throttle is keyed on
)
from zoneinfo import ZoneInfo  # For the Riksbank's own day

import pandas as pd  # For building and typing DataFrames
import requests  # For the session and response status codes
from wrapkit.client import BaseClient  # For the shared HTTP client base
from wrapkit.frames import as_polars as _to_polars  # For converting results to polars
from wrapkit.frames import (
    empty_tidy,  # For the empty tidy frame
    period_end,  # For a period label's last day
    period_start,  # For a period label's first day
    tidy_frame,  # For the shared tidy shape
)
from wrapkit.http import RateLimit, RetryPolicy  # For request limits and retries
from wrapkit.incremental import (
    read_existing,  # For reading a prior extract
    select_new,  # For telling changed values from a new name
    update_frame,  # For updating a CSV
)
from wrapkit.io import write_frame  # For the CSV, Excel and Parquet writers
from wrapkit.log import package_logger  # For the package logger

from riksbank.exceptions import (
    BlockedError,  # For HTML answers instead of data
    RateLimitExceededError,  # For rate-limit and quota refusals
    RiksbankError,  # For the client's error class
    RiksbankHTTPError,  # For non-success answers
    SeriesNotFoundError,  # For unknown series identifiers
)
from riksbank.models import (
    Group,  # For building the group tree
    LatestObservation,  # For building latest observations
    SeriesInfo,  # For building the catalogue
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable  # For callable and iterable hints

    import polars as pl  # For the polars DataFrame type hint
    from wrapkit.cache import CacheDir  # For the cache folder type hint

DEFAULT_BASE_URL = "https://api.riksbank.se"
DEFAULT_TIMEOUT = 60.0
# Cached answers stay fresh for six hours: rates are published once a
# business day (exchange rates at 16:15 Swedish time).
DEFAULT_CACHE_TTL = 6 * 3600.0
# The service's "today" is the day in Sweden, not the user's.
_TIME_ZONE = ZoneInfo("Europe/Stockholm")
# Days of the week, as datetime.date.weekday counts them.
_MONDAY, _THURSDAY, _FRIDAY, _SATURDAY = 0, 3, 4, 5
# update_csv re-checks this many days before each series' last stored date.
DEFAULT_LOOKBACK_DAYS = 30

#: The three APIs, as paths under the base URL.
SWEA = "swea/v1"
SWESTR = "swestr/v1"
MONETARY_POLICY = "monetary_policy_data/v1"

#: Environment variable read for the optional API key.
API_KEY_ENV = "RIKSBANK_API_KEY"
#: The header that carries the API key (Azure API Management).
API_KEY_HEADER = "Ocp-Apim-Subscription-Key"

#: Languages of the SWEA catalogue (``language``).
LANGUAGES = ("en", "sv")

#: SWEA aggregation codes: weekly, monthly, quarterly, yearly.
AGGREGATIONS = ("W", "M", "Q", "Y")

#: The SWESTR identifiers the API documents.
SWESTR_IDS = (
    "SWESTR",
    "SWESTRAVG1W",
    "SWESTRAVG1M",
    "SWESTRAVG2M",
    "SWESTRAVG3M",
    "SWESTRAVG6M",
    "SWESTRINDEX",
    "PRESWESTR",
)

# Where get_swestr starts when no start is given: the first official SWESTR,
# or the year of the test values, whose last one is of 2021-08-31.
_SWESTR_START = "2021-09-01"
_PRESWESTR_START = "2021-01-01"

# The FAQ that states the limits (the English page; read 2026-12-11).
_LIMITS_PAGE = (
    "https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/"
    "retrieving-interest-rates-and-exchange-rates-via-api/"
    "faq--the-api-for-interest-rates-and-exchange-rates/"
)

#: Anonymous use: "5 calls per minute and max 1000 calls per day" per IP
#: address. Every API of the host shares this budget in the process; the
#: daily count is kept in wrapkit's ledger (``~/.cache/wrapkit/rate_limits``).
ANONYMOUS_LIMIT = RateLimit(
    per_minute=5, per_day=1000, source=f"{_LIMITS_PAGE}, read 2026-12-11"
)

#: With a free API key: "200 times per minute with a ceiling of 30,000 calls
#: per week". The weekly ceiling is not enforced by the client.
KEYED_LIMIT = RateLimit(per_minute=200, source=f"{_LIMITS_PAGE}, read 2026-12-11")

# Retries for transient failures (429, 5xx, dropped connections). A numeric
# Retry-After is honoured in full up to two minutes; every attempt waits on
# the throttle.
RETRY_POLICY = RetryPolicy()

#: The dimension columns of the tidy shape, between ``date`` and ``value``.
TIDY_DIMS = ("series_code", "description")
# What identifies a stored row, and the order of the rows in a file. The
# description is a label: it changes when the Riksbank renames a series.
_KEY = ("series_code", "date")

# The package logger. As a library it only emits records; its NullHandler keeps
# them silent until an application (or the CLI) attaches a handler.
_log = package_logger("riksbank")

# Distribution name, for the polars install hint and the User-Agent.
_DIST = "riksbank-client"

# The status of a request over the call limit, and of a used-up quota
# (Azure API Management's quota policy answers 403).
_TOO_MANY = 429
_FORBIDDEN = 403
_UNAUTHORIZED = 401
# No content (SWEA's unknown series) and not found (SWESTR's "no entry"):
# answers without data, which _get interprets and the cache never keeps.
_NO_DATA = frozenset({204, 404})

# Columns of the frames built from the catalogue and the other answers.
_SERIES_COLUMNS = {
    "series_id": "series_code",
    "short_description": "short_description",
    "mid_description": "mid_description",
    "long_description": "long_description",
    "source": "source",
    "group_id": "group_id",
    "first_date": "first_date",
    "last_date": "last_date",
    "closed": "closed",
}
_AGGREGATE_COLUMNS = {
    "year": "year",
    "seqNr": "period",
    "from": "start",
    "to": "end",
    "average": "average",
    "min": "min",
    "max": "max",
    "ultimo": "ultimo",
    "observationCount": "observation_count",
}
_CALENDAR_COLUMNS = {
    "calendarDate": "date",
    "swedishBankday": "bank_day",
    "weekYear": "week_year",
    "weekNumber": "week",
    "quarterNumber": "quarter",
    "ultimo": "ultimo",
}
_SWESTR_COLUMNS = {
    "date": "date",
    "rate": "value",
    "value": "value",
    "startDate": "start_date",
    "pctl12_5": "pctl12_5",
    "pctl87_5": "pctl87_5",
    "volume": "volume",
    "numberOfTransactions": "number_of_transactions",
    "numberOfAgents": "number_of_agents",
    "alternativeCalculation": "alternative_calculation",
    "alternativeCalculationReason": "alternative_calculation_reason",
    "publicationTime": "publication_time",
    "republication": "republication",
}
_FORECAST_SERIES_COLUMNS = (
    "series_code",
    "description",
    "unit",
    "decimals",
    "start_date",
    "source_agency",
    "note",
)
_FORECAST_COLUMNS = (
    "series_code",
    "description",
    "unit",
    "policy_round",
    "forecast_cutoff_date",
    "policy_round_end_date",
    "date",
    "value",
    "is_forecast",
)


class RiksbankClient(BaseClient):  # ruff: ignore[too-many-public-methods] - one facade over three APIs
    """
    This class is a thin, typed wrapper over the Riksbank's SWEA, SWESTR and forecast APIs.

    The session, User-Agent, timeout, retries, the
    ``Ocp-Apim-Subscription-Key`` header with the key's masking, the throttle
    and the opt-in cache come from :class:`wrapkit.client.BaseClient`.

    Example:
        >>> client = RiksbankClient()
        >>> df = client.get_observations("SEKEURPMI", start="2026-12")
        >>> df.columns.tolist()
        ['date', 'series_code', 'description', 'value', 'unit']

    The client can be used as a context manager to ensure the underlying HTTP
    session is closed::

        with RiksbankClient() as client:
            latest = client.get_latest(["SEKEURPMI", "SECBREPOEFF"])
    """

    distribution = _DIST
    project_url = "https://github.com/hmorao95/riksbank-client"
    default_base_url = DEFAULT_BASE_URL
    default_timeout = DEFAULT_TIMEOUT
    retry_policy = RETRY_POLICY
    logger = _log
    error_class = RiksbankError
    key_env = API_KEY_ENV
    # The key travels in a header; a ?subscription-key= query would be masked
    # in log records too.
    key_params = ("subscription-key",)
    key_header = API_KEY_HEADER
    default_cache_ttl = DEFAULT_CACHE_TTL
    # The client's User-Agent is sent even through a caller's session.
    force_user_agent = True
    # The limit and the throttle key depend on the key: see _rate_limit and
    # _throttle_key.

    def __init__(  # ruff: ignore[too-many-parameters] - keyword-only configuration
        self,
        *,
        api_key: str | None = None,
        lang: str = "en",
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
        requests_per_second: float | None = None,
        cache_dir: CacheDir = None,
        cache_ttl: float = DEFAULT_CACHE_TTL,
    ) -> None:
        """
        This method configures the client.

        Args:
            api_key: A free API key from the Riksbank's developer portal. When
                ``None`` (default), the ``RIKSBANK_API_KEY`` environment
                variable is read; pass ``""`` to stay anonymous. It is sent in
                the ``Ocp-Apim-Subscription-Key`` header and masked in logs.
            lang: Language of the SWEA catalogue and group names, ``"en"``
                (default) or ``"sv"`` (case-insensitive).
            base_url: Root URL of the APIs.
            timeout: Per-request timeout in seconds.
            session: An existing :class:`requests.Session` to reuse. When
                omitted, the client creates and owns one.
            requests_per_second: Request rate. ``None`` (default) or ``0``
                means as fast as the limit allows: :data:`ANONYMOUS_LIMIT`
                (one request every 12 s, 1,000 a day) without a key,
                :data:`KEYED_LIMIT` (one every 0.3 s) with one. A slower rate
                is allowed. Every client of the same host shares one budget.
            cache_dir: Directory of an on-disk answer cache. Off by default
                (``None``): every call asks the service. Pass a folder, or
                :data:`wrapkit.cache.DEFAULT_CACHE_DIR` for
                ``~/.cache/riksbank``.
            cache_ttl: Seconds a cached answer stays fresh (six hours by
                default); ``0`` always asks the service again.

        Raises:
            ValueError: If ``lang`` is not ``"en"`` or ``"sv"``.
            RateLimitError: If ``requests_per_second`` is faster than the
                limit allows (``wrapkit.http.RateLimitError``).
        """  # ruff: ignore[extraneous-docstring-exception] - RateLimitError propagates from wrapkit Throttle
        language = str(lang).strip().lower()
        if language not in LANGUAGES:
            msg = f"lang must be one of {', '.join(LANGUAGES)}, got {lang!r}."
            raise ValueError(msg)
        self.lang = language
        # BaseClient reads the key (``api_key``, else RIKSBANK_API_KEY; blank
        # means none) and registers it for masking, then builds the session
        # (closed by ``close`` only when it made it), the cache and the
        # throttle: one per host and access level, shared by every client in
        # the process, which gates every network request (retries included,
        # cache hits excluded).
        super().__init__(
            # Strip a trailing slash so path joins never produce a double slash.
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            session=session,
            api_key=api_key,
            requests_per_second=requests_per_second,
            cache_dir=cache_dir,
            cache_ttl=cache_ttl,
        )
        # The SWEA catalogue, fetched once per client when first needed.
        self._catalogue: dict[str, SeriesInfo] | None = None

    @property
    def has_api_key(self) -> bool:
        """This method tells whether requests carry an API key (the key itself is never exposed)."""
        return self._api_key is not None

    @override
    def _repr_fields(self) -> dict[str, object]:
        """
        This method returns what ``repr`` shows: the language and whether a key is set.

        Returns:
            ``lang`` and ``api_key`` (``True`` or ``False``, never the key),
            so ``repr`` reads ``RiksbankClient(lang='en', api_key=False)``.
        """
        return {"lang": self.lang, "api_key": self.has_api_key}

    # -- low-level ---------------------------------------------------------

    @override
    def _rate_limit(self) -> RateLimit:
        """
        This method returns the limit for this client: the keyed one with a key.

        Returns:
            :data:`KEYED_LIMIT` or :data:`ANONYMOUS_LIMIT`.
        """
        return KEYED_LIMIT if self.has_api_key else ANONYMOUS_LIMIT

    @override
    def _throttle_key(self) -> str:
        """
        This method returns the key the throttle shares its history under.

        Keyed and anonymous calls are counted separately; the name holds the
        host, never the API key.

        Returns:
            The base URL's host (``api.riksbank.se``), with ``-key`` appended
            for a client with a key.
        """
        host = urlsplit(self.base_url).netloc or self.base_url
        return f"{host}-key" if self.has_api_key else host

    @override
    def _announce(
        self,
        method: str,
        label: str,
        pairs: list[tuple[str, Any]],
        body: object = None,
    ) -> None:
        """
        This method logs a request at DEBUG: method, path and the URL-encoded query.

        Args:
            method: The HTTP method.
            label: The path under the base URL, such as ``swea/v1/Groups``.
            pairs: Its query parameters (the key is a header, never here).
            body: The request body (none: every request is a GET).
        """
        del body
        self.logger.debug("%s %s %s", method, label, urlencode(pairs))

    @override
    def _check(self, resp: requests.Response, label: str) -> None:
        """
        This method refuses an error answer, or an HTML page, with the package's errors.

        HTTP 204 (no content) and 404 pass: :meth:`_get` decides what they
        mean for the request. This runs on every answer from the network,
        before the opt-in cache stores it.

        Args:
            resp: The answer.
            label: The request's path (unused: the messages quote the URL).

        Raises:
            BlockedError: If a success answer is an HTML page.
        """
        del label
        if resp.status_code in _NO_DATA:
            return
        if not resp.ok:
            _raise_for_error(resp, self._redact.redact)
        if "html" in resp.headers.get("Content-Type", "").lower():
            msg = (
                f"The Riksbank answered {resp.url} with an HTML page instead "
                "of data (a gateway or bot-protection page?). Try again later; "
                "the client does not try to get past it."
            )
            raise BlockedError(msg)

    @override
    def _cacheable(self, resp: requests.Response) -> bool:
        """
        This method caches only answers with data: JSON, not HTTP 204 or 404.

        Args:
            resp: An answer that passed :meth:`_check`.

        Returns:
            Whether the answer is a success with a JSON body.
        """
        if resp.status_code in _NO_DATA:
            return False
        try:
            resp.json()
        except ValueError:
            return False
        return True

    def _get(
        self,
        api: str,
        path: str,
        params: list[tuple[str, str]] | None = None,
        *,
        not_found_ok: bool = False,
    ) -> Any:
        """
        This method performs a GET request (or reads the cache) and returns the JSON body.

        Args:
            api: One of :data:`SWEA`, :data:`SWESTR`, :data:`MONETARY_POLICY`.
            path: The path under the API, with its segments already quoted.
            params: The query parameters, in order.
            not_found_ok: Return ``None`` for HTTP 404 (SWESTR's "no entry
                found") instead of raising.

        Returns:
            The decoded JSON payload, or ``None`` when the service has no
            content (HTTP 204, SWEA's answer to an unknown series or an empty
            range) or, with ``not_found_ok``, nothing found (HTTP 404).

        Raises:
            RateLimitExceededError: If the service refuses the call limit.
            RiksbankHTTPError: If the response status is another failure.
            BlockedError: If a success answer is an HTML page.
            ValueError: If a success response is not JSON.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _raise_for_error
        # BaseClient sends it (cache lookup, throttle, retries, User-Agent and
        # key headers), then _check refuses errors and HTML pages, and only
        # answers with data are cached (_cacheable).
        response = self._send(
            "GET",
            f"{api}/{path}",
            params=params or [],
            headers={"Accept": "application/json"},
            cache=True,
        )
        if response.status_code == requests.codes.no_content or (
            not_found_ok and response.status_code == requests.codes.not_found
        ):
            return None
        if response.status_code == requests.codes.not_found:
            _raise_for_error(response, self._redact.redact)
        try:
            return response.json()
        except ValueError as exc:
            msg = f"The Riksbank answered {response.url} with a body that is not JSON."
            raise ValueError(msg) from exc

    def _language(self) -> list[tuple[str, str]]:
        """
        This method returns the ``language`` query of the SWEA catalogue requests.

        Returns:
            One parameter pair.
        """
        return [("language", self.lang)]

    # -- SWEA catalogue ----------------------------------------------------

    def get_series(self, group_id: int | None = None) -> list[SeriesInfo]:
        """
        This method fetches the SWEA series catalogue (all series, or one group's).

        Args:
            group_id: Only the series of this group (``Series/ByGroup``);
                ``None`` (default) for every series.

        Returns:
            One :class:`SeriesInfo` per series, in the service's order.
        """
        if group_id is None:
            return list(self._series_catalogue().values())
        payload = self._get(SWEA, f"Series/ByGroup/{int(group_id)}", self._language())
        return [SeriesInfo.from_dict(item) for item in _as_list(payload)]

    def _series_catalogue(self) -> dict[str, SeriesInfo]:
        """
        This method returns every series by identifier, fetching the catalogue once.

        Returns:
            The catalogue, keyed by upper-case series identifier.
        """
        if self._catalogue is None:
            payload = _as_list(self._get(SWEA, "Series", self._language()))
            infos = [SeriesInfo.from_dict(item) for item in payload]
            self._catalogue = {info.series_id.upper(): info for info in infos}
            _log.info("Fetched the catalogue of %d series", len(infos))
        return self._catalogue

    def _infos(self, series_ids: list[str]) -> list[SeriesInfo]:
        """
        This method looks series up in the catalogue.

        Args:
            series_ids: Normalised identifiers.

        Returns:
            Their descriptions, in order.

        Raises:
            SeriesNotFoundError: If any identifier is not in the catalogue.
        """
        catalogue = self._series_catalogue()
        missing = [s for s in series_ids if s not in catalogue]
        if missing:
            raise SeriesNotFoundError(missing)
        return [catalogue[s] for s in series_ids]

    def get_series_info(self, series_id: str) -> SeriesInfo:
        """
        This method returns the description of one series, from the catalogue.

        Args:
            series_id: The series identifier (case-insensitive).

        Returns:
            Its :class:`SeriesInfo`.
        """
        return self._infos([_one_id(series_id)])[0]

    def series_frame(self, group_id: int | None = None) -> pd.DataFrame:
        """
        This method returns the series catalogue as a DataFrame.

        Args:
            group_id: Only the series of this group; ``None`` for all.

        Returns:
            Columns ``series_code``, ``short_description``,
            ``mid_description``, ``long_description``, ``source``,
            ``group_id``, ``first_date``, ``last_date`` and ``closed``.
        """
        return _series_to_frame(self.get_series(group_id))

    def search_series(self, query: str, *, include_closed: bool = True) -> pd.DataFrame:
        """
        This method searches the series catalogue by words.

        Every word of ``query`` must appear (case-insensitive) in the series
        identifier, one of its descriptions or its source.

        Args:
            query: Words to look for, for example ``"euro"`` or
                ``"government bond 10"``.
            include_closed: Also return discontinued series.

        Returns:
            The matching rows of :meth:`series_frame`.
        """
        words = str(query).lower().split()
        found = [
            info
            for info in self.get_series()
            if (include_closed or not info.closed)
            and all(word in _haystack(info) for word in words)
        ]
        _log.info("%d series match %r", len(found), query)
        return _series_to_frame(found)

    def get_groups(self) -> list[Group]:
        """
        This method fetches the SWEA group tree, flattened depth-first.

        Returns:
            One :class:`Group` per node, the root first, each followed by its
            children.
        """
        payload = self._get(SWEA, "Groups", self._language())
        roots = payload if isinstance(payload, list) else [payload]
        groups: list[Group] = []
        for root in roots:
            _flatten_group(root, None, 0, groups)
        return groups

    def groups_frame(self) -> pd.DataFrame:
        """
        This method returns the group tree as a DataFrame.

        Returns:
            Columns ``group_id``, ``name``, ``description``, ``parent_id``
            and ``depth``, depth-first.
        """
        rows = [
            {
                "group_id": g.group_id,
                "name": g.name,
                "description": g.description,
                "parent_id": g.parent_id,
                "depth": g.depth,
            }
            for g in self.get_groups()
        ]
        frame = pd.DataFrame(
            rows, columns=["group_id", "name", "description", "parent_id", "depth"]
        )
        frame["parent_id"] = frame["parent_id"].astype("Int64")
        return frame

    # -- SWEA latest values ------------------------------------------------

    def get_latest(self, series_ids: str | Iterable[str]) -> list[LatestObservation]:
        """
        This method fetches the latest observation of one or more series.

        One request per series (``Observations/Latest``).

        Args:
            series_ids: A series identifier, a comma-separated string of
                them, or an iterable (case-insensitive).

        Returns:
            One :class:`LatestObservation` per series, in the requested order.

        Raises:
            SeriesNotFoundError: If the service has no such series.
        """
        values: list[LatestObservation] = []
        missing: list[str] = []
        for series_id in _normalise_ids(series_ids):
            payload = self._get(SWEA, f"Observations/Latest/{_segment(series_id)}")
            if payload is None:
                missing.append(series_id)
                continue
            values.append(LatestObservation.from_dict(series_id, _as_dict(payload)))
        if missing:
            raise SeriesNotFoundError(missing)
        _log.info("Fetched the latest value of %d series", len(values))
        return values

    def latest_frame(self, series_ids: str | Iterable[str]) -> pd.DataFrame:
        """
        This method fetches the latest observations as a DataFrame, one row per series.

        Args:
            series_ids: Series identifiers (see :meth:`get_latest`).

        Returns:
            Columns ``series_code``, ``date`` and ``value``.
        """
        rows = [
            {"series_code": v.series_id, "date": v.date, "value": v.value}
            for v in self.get_latest(series_ids)
        ]
        return _dated(pd.DataFrame(rows, columns=["series_code", "date", "value"]))

    def latest_by_group(self, group_id: int) -> pd.DataFrame:
        """
        This method fetches the latest observation of every series in a group (one request).

        Args:
            group_id: The group, for example ``130`` (currencies against SEK).

        Returns:
            Columns ``series_code``, ``date`` and ``value``, in the service's
            order (empty when the group has no series).
        """
        payload = self._get(SWEA, f"Observations/Latest/ByGroup/{int(group_id)}")
        rows = [
            {
                "series_code": str(item.get("seriesId", "")),
                "date": item.get("date"),
                "value": item.get("value"),
            }
            for item in _as_list(payload)
        ]
        return _dated(pd.DataFrame(rows, columns=["series_code", "date", "value"]))

    # -- SWEA observations -------------------------------------------------

    @overload
    def get_observations(
        self,
        series_ids: str | Iterable[str],
        *,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def get_observations(
        self,
        series_ids: str | Iterable[str],
        *,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def get_observations(
        self,
        series_ids: str | Iterable[str],
        *,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """
        This method fetches observations of one or more series as a tidy DataFrame.

        The catalogue is fetched once per client (one request) for the
        descriptions and first dates, then each series takes one request.

        Args:
            series_ids: A series identifier, a comma-separated string of
                them, or an iterable (case-insensitive).
            start: First date or period (``"2020"``, ``"2020-Q2"``,
                ``"2020-06"``, ``"2020-06-15"``); the series' first
                observation when ``None``.
            end: Last date or period, which covers all of it (``"2024"``
                keeps all of 2024); the latest observation when ``None``.
            wide: When ``True``, pivot to ``date`` plus one column per
                requested series, in alphabetical order; a series without
                values in the range has an empty column.
            as_polars: When ``True``, return a :class:`polars.DataFrame`
                (requires the ``polars`` extra).

        Returns:
            The tidy long shape: ``date`` (``datetime64[ns]``),
            ``series_code``, ``description`` (the series' mid description),
            ``value`` (``float64``) and ``unit`` (always ``<NA>``: the API
            states no units), sorted by series code then date. With
            ``wide=True``, one column per series code. No rows when ``start``
            lies after ``end``.

        Raises:
            SeriesNotFoundError: If any identifier is not in the catalogue.
            ValueError: If a bound cannot be parsed.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _infos and the bound helpers
        wanted = _normalise_ids(series_ids)
        low, high = _first_day(start), _last_day(end)
        infos = self._infos(wanted)
        frames = [self._observations(info, low, high) for info in infos]
        frame = _concat_tidy(frames)
        _log.info("Fetched %d observations for %d series", len(frame), len(wanted))
        if wide:
            frame = _to_wide(frame, [info.series_id for info in infos])
        return _to_polars(frame, _DIST) if as_polars else frame

    def _observations(
        self, info: SeriesInfo, low: dt.date | None, high: dt.date | None
    ) -> pd.DataFrame:
        """
        This method fetches one series' observations between two dates.

        Args:
            info: The series.
            low: First date, or ``None`` for the series' first observation.
            high: Last date, or ``None`` for today.

        Returns:
            Its tidy rows (an empty tidy frame when the range has none).
        """
        first = _later(low, info.first_date)
        # The service answers HTTP 400 when an open range starts after today,
        # as it does when today's value is already stored.
        if first is None or first > (high or _today()):
            return empty_tidy(TIDY_DIMS)
        path = f"Observations/{_segment(info.series_id)}/{first.isoformat()}"
        if high is not None:
            path += f"/{high.isoformat()}"
        rows = _as_list(self._get(SWEA, path))
        _log.debug("Series %s: %d observations", info.series_id, len(rows))
        if not rows:
            return empty_tidy(TIDY_DIMS)
        frame = pd.DataFrame(
            {
                "date": [r.get("date") for r in rows],
                "series_code": info.series_id,
                "description": info.description,
                "value": [r.get("value") for r in rows],
            }
        )
        return tidy_frame(frame, TIDY_DIMS)

    def to_csv(
        self,
        path: str | Path,
        series_ids: str | Iterable[str],
        *,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to a CSV file.

        Args:
            path: Destination CSV path.
            series_ids: Series identifiers (see :meth:`get_observations`).
            start: First date or period (see :meth:`get_observations`).
            end: Last date or period (see :meth:`get_observations`). One
                before ``start`` is an error here, so that a slip does not
                replace a good file with an empty one.
            wide: Write one column per series.

        Returns:
            The number of rows written.
        """
        _refuse_exchanged(start, end)
        frame = self.get_observations(series_ids, start=start, end=end, wide=wide)
        write_frame(frame, path, "csv")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_excel(
        self,
        path: str | Path,
        series_ids: str | Iterable[str],
        *,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to an Excel workbook (sheet ``data``).

        Args:
            path: Destination ``.xlsx`` path.
            series_ids: Series identifiers (see :meth:`get_observations`).
            start: First date or period (see :meth:`get_observations`).
            end: Last date or period (see :meth:`get_observations`). One
                before ``start`` is an error here, so that a slip does not
                replace a good file with an empty one.
            wide: Write one column per series.

        Returns:
            The number of rows written.
        """
        _refuse_exchanged(start, end)
        frame = self.get_observations(series_ids, start=start, end=end, wide=wide)
        write_frame(frame, path, "excel")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_parquet(
        self,
        path: str | Path,
        series_ids: str | Iterable[str],
        *,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> Path:
        """
        This method fetches observations and writes them to a Parquet file.

        Args:
            path: Destination ``.parquet`` path.
            series_ids: Series identifiers (see :meth:`get_observations`).
            start: First date or period (see :meth:`get_observations`).
            end: Last date or period (see :meth:`get_observations`). One
                before ``start`` is an error here, so that a slip does not
                replace a good file with an empty one.
            wide: Write one column per series.

        Returns:
            The path that was written.
        """
        _refuse_exchanged(start, end)
        frame = self.get_observations(series_ids, start=start, end=end, wide=wide)
        written = write_frame(frame, path, "parquet")
        _log.info("Wrote %d rows to %s", len(frame), written)
        return written

    # -- SWEA aggregates, cross rates, calendar ----------------------------

    def get_aggregates(
        self,
        series_id: str,
        aggregation: str = "M",
        *,
        start: str | None = None,
        end: str | None = None,
    ) -> pd.DataFrame:
        """
        This method fetches weekly, monthly, quarterly or yearly aggregates of a series.

        The service computes them from the daily observations. It leaves out a
        period that has not ended yet, and one that ``start`` or ``end`` cuts:
        monthly aggregates from ``"2026-01-15"`` begin with February.

        Weeks follow ISO 8601: a week belongs to the year, quarter or month
        that holds its Thursday. Weekly aggregates between two such periods
        have all their weeks, so ``start="2026"`` begins with week 1 of 2026,
        from 29 December 2025, and years asked for one by one neither lose nor
        repeat a week. A day is taken as given: from ``"2026-01-01"`` on,
        week 1 is missing, and a warning in the log names it.

        Args:
            series_id: The series identifier.
            aggregation: ``"W"``, ``"M"`` (default), ``"Q"`` or ``"Y"``.
            start: First date or period; the series' first observation when
                ``None``.
            end: Last date or period; today when ``None`` or later than today.

        Returns:
            Columns ``series_code``, ``year`` (for weeks, the ISO year),
            ``period`` (the week, month or quarter number in the year),
            ``start`` and ``end`` (the period's first and last banking day),
            ``average``, ``min``, ``max``, ``ultimo`` (the value on the
            period's last banking day) and ``observation_count``. Empty when
            ``start`` lies after ``end``.

        Raises:
            ValueError: If ``aggregation`` is not one of :data:`AGGREGATIONS`,
                or several identifiers are given.
        """
        code = str(aggregation).strip().upper()
        if code not in AGGREGATIONS:
            msg = f"aggregation must be one of {', '.join(AGGREGATIONS)}, got {aggregation!r}."
            raise ValueError(msg)
        info = self._infos([_one_id(series_id)])[0]
        low, high = _first_day(start), _last_day(end)
        if code == "W":
            low, high = _first_week(start, low), _last_week(end, high)
        if high is not None:
            # Today cuts the running period, so the service leaves it out.
            high = min(high, _today())
        first = _later(low, info.first_date)
        columns = ["series_code", *_AGGREGATE_COLUMNS.values()]
        if first is None or first > (high or _today()):
            return pd.DataFrame(columns=columns)
        path = (
            f"ObservationAggregates/{_segment(info.series_id)}/{code}/"
            f"{first.isoformat()}"
        )
        if high is not None:
            path += f"/{high.isoformat()}"
        frame = pd.DataFrame(_as_list(self._get(SWEA, path)))
        frame = frame.rename(columns=_AGGREGATE_COLUMNS)
        frame.insert(0, "series_code", info.series_id)
        frame = frame.reindex(columns=columns)
        for col in ("start", "end"):
            frame[col] = pd.to_datetime(frame[col]).astype("datetime64[ns]")
        return frame

    def get_cross_rates(
        self,
        base: str,
        quote_series: str,
        *,
        start: str,
        end: str | None = None,
    ) -> pd.DataFrame:
        """
        This method fetches the cross rate of two currencies, computed against the krona.

        For example ``get_cross_rates("SEKUSDPMI", "SEKEURPMI", ...)`` gives
        the price of one US dollar in euros.

        One request, plus the catalogue (once per client) when the answer is
        empty: the service says nothing about an identifier it does not know.

        Args:
            base: The series of the currency priced (``SEKUSDPMI``).
            quote_series: The series of the currency it is priced in
                (``SEKEURPMI``).
            start: First date or period.
            end: Last date or period; today when ``None``.

        Returns:
            Columns ``date``, ``base``, ``quote`` and ``value`` (empty when
            the range has no values).

        Raises:
            SeriesNotFoundError: If the answer is empty and an identifier is
                not in the catalogue.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _infos
        one, two = _one_id(base), _one_id(quote_series)
        low, high = _first_day(start), _last_day(end)
        path = f"CrossRates/{_segment(one)}/{_segment(two)}/{_iso(low)}"
        if high is not None:
            path += f"/{high.isoformat()}"
        rows = [
            {"date": r.get("date"), "base": one, "quote": two, "value": r.get("value")}
            for r in _as_list(self._get(SWEA, path))
        ]
        if not rows:
            # HTTP 204 for an unknown series too: tell the two cases apart.
            self._infos([one, two])
        _log.info("Fetched %d cross rates %s/%s", len(rows), one, two)
        return _dated(pd.DataFrame(rows, columns=["date", "base", "quote", "value"]))

    def calendar_days(self, start: str, end: str | None = None) -> pd.DataFrame:
        """
        This method fetches the Swedish banking-day calendar.

        Args:
            start: First date or period.
            end: Last date or period; today when ``None``. The service answers
                at most a year past today.

        Returns:
            Columns ``date``, ``bank_day`` (a Swedish banking day),
            ``week_year``, ``week`` (ISO 8601), ``quarter`` and ``ultimo``
            (the last banking day of the month).
        """
        low, high = _first_day(start), _last_day(end)
        path = f"CalendarDays/{_iso(low)}"
        if high is not None:
            path += f"/{high.isoformat()}"
        frame = pd.DataFrame(_as_list(self._get(SWEA, path)))
        frame = frame.rename(columns=_CALENDAR_COLUMNS).reindex(
            columns=list(_CALENDAR_COLUMNS.values())
        )
        frame["date"] = pd.to_datetime(frame["date"]).astype("datetime64[ns]")
        return frame

    # -- SWESTR ------------------------------------------------------------

    def get_swestr(
        self,
        rate_id: str = "SWESTR",
        *,
        start: str | None = None,
        end: str | None = None,
        all_publications: bool = False,
    ) -> pd.DataFrame:
        """
        This method fetches SWESTR, its compounded averages or its index over a period.

        Args:
            rate_id: ``SWESTR`` (default), a compounded average
                (``SWESTRAVG1W``, ``SWESTRAVG1M``, ``SWESTRAVG2M``,
                ``SWESTRAVG3M``, ``SWESTRAVG6M``), the index
                (``SWESTRINDEX``), or ``PRESWESTR`` (the 2021 test values).
            start: First date or period. By default ``2021-09-01``, the first
                official SWESTR, or ``2021-01-01`` for ``PRESWESTR``, whose
                last value is of 31 August 2021.
            end: Last date or period; the latest publication when ``None``.
            all_publications: For a rate (not an average or the index),
                return every publication of a day, republications included,
                instead of the final one.

        Returns:
            ``date``, ``rate_id`` and ``value``, followed by what the service
            sends for the kind of rate: for SWESTR the percentiles
            ``pctl12_5`` and ``pctl87_5``, ``volume``,
            ``number_of_transactions``, ``number_of_agents``,
            ``alternative_calculation`` and its reason; for an average its
            ``start_date``; and for all, ``publication_time`` and
            ``republication``. Empty when nothing was published in the period.

        Raises:
            SeriesNotFoundError: If the service has nothing under an
                identifier that is not one of :data:`SWESTR_IDS`.
        """
        name = _one_id(rate_id)
        kind = _swestr_kind(name)
        prefix = f"{kind}/" if kind else ("all/" if all_publications else "")
        if start is None:
            start = _PRESWESTR_START if name == "PRESWESTR" else _SWESTR_START
        params = [("fromDate", _iso(_first_day(start)))]
        high = _last_day(end)
        if high is not None:
            params.append(("toDate", high.isoformat()))
        payload = self._get(
            SWESTR, f"{prefix}{_segment(name)}", params, not_found_ok=True
        )
        rows = (
            payload
            if isinstance(payload, list)
            else ([] if payload is None else [payload])
        )
        if not rows and name not in SWESTR_IDS:
            raise SeriesNotFoundError([name])
        frame = _swestr_frame(name, rows)
        _log.info("Fetched %d %s values", len(frame), name)
        return frame

    def swestr_latest(self, rate_id: str = "SWESTR") -> pd.DataFrame:
        """
        This method fetches the latest publication of SWESTR, an average or the index.

        Args:
            rate_id: See :meth:`get_swestr`.

        Returns:
            One row, with the columns of :meth:`get_swestr` (empty if the
            service has none).

        Raises:
            SeriesNotFoundError: As :meth:`get_swestr`.
        """
        name = _one_id(rate_id)
        kind = _swestr_kind(name)
        path = f"{kind}/latest/{_segment(name)}" if kind else f"latest/{_segment(name)}"
        payload = self._get(SWESTR, path, not_found_ok=True)
        if payload is None and name not in SWESTR_IDS:
            raise SeriesNotFoundError([name])
        return _swestr_frame(name, [] if payload is None else [_as_dict(payload)])

    # -- Monetary policy forecasts -----------------------------------------

    def policy_rounds(self) -> list[str]:
        """
        This method lists the monetary policy rounds that have forecasts.

        Returns:
            Round names such as ``"2026:3"``, as the service orders them.
        """
        payload = _as_dict(self._get(MONETARY_POLICY, "forecasts/policy_rounds"))
        return [str(r) for r in payload.get("data") or []]

    def forecast_series(self) -> pd.DataFrame:
        """
        This method lists the series of the Monetary Policy Report forecasts.

        Identifiers read COUNTRY-FREQUENCY-AREA-DECOMPOSITION-UNIT-ADJUSTED,
        for example ``SEQGDPNAASA`` (Swedish quarterly GDP, seasonally
        adjusted).

        Returns:
            Columns ``series_code``, ``description``, ``unit``, ``decimals``,
            ``start_date``, ``source_agency`` and ``note``.
        """
        payload = _as_dict(self._get(MONETARY_POLICY, "forecasts/series_ids"))
        rows = []
        for item in payload.get("data") or []:
            meta = item.get("metadata") or {}
            rows.append(
                {
                    "series_code": item.get("series_id"),
                    "description": meta.get("description"),
                    "unit": meta.get("unit"),
                    "decimals": meta.get("decimals"),
                    "start_date": meta.get("start_date"),
                    "source_agency": meta.get("source_agency"),
                    "note": meta.get("note"),
                }
            )
        frame = pd.DataFrame(rows, columns=list(_FORECAST_SERIES_COLUMNS))
        frame["start_date"] = pd.to_datetime(frame["start_date"]).astype(
            "datetime64[ns]"
        )
        return frame

    def get_forecasts(
        self,
        series_ids: str | Iterable[str] | None = None,
        *,
        policy_round: str | None = None,
    ) -> pd.DataFrame:
        """
        This method fetches Monetary Policy Report forecasts and outcomes, by vintage.

        Each policy round's vintage holds the outcomes up to its forecast
        cut-off date and the forecasts after it. One request per series;
        without series, one request for every series (a large answer).

        Args:
            series_ids: Forecast series (see :meth:`forecast_series`), or
                ``None`` for all.
            policy_round: Only this round, for example ``"2026:3"``.

        Returns:
            Columns ``series_code``, ``description``, ``unit``,
            ``policy_round``, ``forecast_cutoff_date``,
            ``policy_round_end_date``, ``date``, ``value`` and
            ``is_forecast`` (the date is after the cut-off), sorted by series,
            round and date.

        Raises:
            SeriesNotFoundError: If the service does not know a series.
            RiksbankHTTPError: If it knows no such round, or refuses the
                request. It answers alike for an unknown series and an
                unknown round, so with ``policy_round`` the message names
                both.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _raise_no_forecasts
        wanted: list[str | None] = (
            list(_normalise_ids(series_ids)) if series_ids is not None else [None]
        )
        rows: list[dict[str, Any]] = []
        for series in wanted:
            params: list[tuple[str, str]] = []
            if series is not None:
                params.append(("series", series))
            if policy_round is not None:
                params.append(("policy_round_name", str(policy_round).strip()))
            try:
                payload = _as_dict(self._get(MONETARY_POLICY, "forecasts", params))
            except RiksbankHTTPError as exc:
                if exc.status_code != requests.codes.not_found or not params:
                    raise
                _raise_no_forecasts(exc, series, policy_round)
            rows.extend(_forecast_rows(payload.get("data") or []))
        frame = _forecast_frame(rows)
        _log.info("Fetched %d forecast rows", len(frame))
        return frame

    # -- incremental -------------------------------------------------------

    def new_observations(
        self,
        existing: pd.DataFrame | str | Path | None,
        series_ids: str | Iterable[str] | None = None,
    ) -> pd.DataFrame:
        """
        This method returns only the observations newer than what ``existing`` holds.

        For each series the latest stored ``date`` is the cutoff and only
        strictly later rows are returned; series absent from ``existing`` come
        in full. Unlike :meth:`update_csv`, revised older values are not
        looked for. The rows carry the current description of their series,
        which can differ from the stored one after a rename.

        Args:
            existing: A tidy DataFrame, a CSV written by this library, or
                ``None`` for a first run.
            series_ids: Series to refresh; inferred from ``existing`` when
                ``None``.

        Returns:
            Only the new rows, in the tidy shape.
        """
        existing_df = _load_existing(existing)
        return self._fetch_after(existing_df, series_ids, lookback_days=None)

    def update_csv(
        self,
        path: str | Path,
        series_ids: str | Iterable[str] | None = None,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> pd.DataFrame:
        """
        This method incrementally updates a tidy CSV file in place.

        On the first run (file missing) the full history is written. Later
        runs fetch, for each series, the observations from ``lookback_days``
        before its last stored date onwards and compare them with what the
        file holds. Rows are upserted on series and date: new dates are
        appended and changed values overwrite the stored ones; older values
        are kept as stored. Series not yet in the file are added in full. The
        file is left untouched when nothing is new or changed.

        A series has one description in the file, the current one: when the
        Riksbank has renamed it, or the client's ``lang`` differs from the
        one the file was written in, every stored row of an updated series
        takes the new description, and a warning in the log names the series.
        Series that are not updated keep theirs. The update is
        wrapkit's ``update_frame``: the file has the same bytes on every run,
        and a stored file with other columns than the tidy shape raises
        ``wrapkit.incremental.SchemaChangeError``.

        Args:
            path: The CSV file to create or update.
            series_ids: Series to refresh; required on the first run,
                otherwise inferred from the file.
            lookback_days: Days before each series' last stored date that are
                re-checked (30 by default; ``0`` re-checks only the last
                stored date).

        Returns:
            The rows newly added or whose value changed (empty when the file
            was current). Rows that only took a new description are not
            among them.

        Raises:
            ValueError: If ``lookback_days`` is negative.
        """
        if lookback_days < 0:
            msg = f"lookback_days must be zero or more, got {lookback_days!r}"
            raise ValueError(msg)
        csv_path = Path(path)
        existed = csv_path.exists()
        existing_df = _load_existing(csv_path if existed else None)
        fresh = self._fetch_after(existing_df, series_ids, lookback_days=lookback_days)
        if fresh.empty and existed:
            # Nothing fetched: the stored file is left as it is.
            _log.info("%s is already up to date", csv_path)
            return fresh
        names = dict(zip(fresh["series_code"], fresh["description"], strict=True))
        renamed = _renamed_rows(existing_df, names)
        for code in renamed["series_code"].unique():
            _log.warning("%s is now called %r in %s", code, names[code], csv_path)
        result = update_frame(
            csv_path,
            # On a date in both, update_frame keeps the last row: the fetched one.
            _concat_tidy([renamed, fresh]),
            _KEY,
            value_cols=["value", "unit", "description"],
            number_cols=["value"],
        )
        # A new name alone is not a change of the data.
        changes = select_new(result.changes, existing_df, list(_KEY), ["value", "unit"])
        if result.created:
            _log.info("Created %s with %d rows", csv_path, result.rows)
        elif not result.written:
            _log.info("%s is already up to date", csv_path)
        else:
            _log.info(
                "Added or revised %d observations in %s (%d rows total)",
                len(changes),
                csv_path,
                result.rows,
            )
        return changes

    def _fetch_after(
        self,
        existing_df: pd.DataFrame,
        series_ids: str | Iterable[str] | None,
        *,
        lookback_days: int | None,
    ) -> pd.DataFrame:
        """
        This method fetches the target series, keeping rows past each stored series' cutoff.

        The cutoff is the latest date ``existing_df`` holds for the series.
        With ``lookback_days=None`` only rows strictly after it are kept;
        otherwise rows on or after ``lookback_days`` before it are kept, so
        changed values can be compared. Series absent from ``existing_df`` are
        fetched in full; the others from their own cutoff.

        Args:
            existing_df: The stored rows, as :func:`_load_existing` returns.
            series_ids: Series to refresh; inferred from ``existing_df`` when
                ``None``.
            lookback_days: Days re-checked before the cutoff, or ``None`` for a
                strictly-newer cutoff.

        Returns:
            The fetched rows past each series' cutoff, in the tidy shape.

        Raises:
            ValueError: If no series can be determined (empty ``existing_df``
                and no ``series_ids``).
        """
        if series_ids is not None:
            wanted = _normalise_ids(series_ids)
        elif not existing_df.empty:
            wanted = [str(c) for c in existing_df["series_code"].unique()]
        else:
            msg = "Provide series identifiers when there is no existing data to update."
            raise ValueError(msg)

        last_seen: dict[str, dt.date] = {}
        if not existing_df.empty:
            maxima = (
                existing_df.dropna(subset=["date"]).groupby("series_code")["date"].max()
            )
            last_seen = {str(c): pd.Timestamp(ts).date() for c, ts in maxima.items()}
        window = dt.timedelta(days=lookback_days or 0)

        frames: list[pd.DataFrame] = []
        for info in self._infos(wanted):
            cutoff = last_seen.get(info.series_id)
            if cutoff is None:
                frames.append(self._observations(info, None, None))
                continue
            if lookback_days is None:
                fresh = self._observations(info, cutoff + dt.timedelta(days=1), None)
            else:
                fresh = self._observations(info, cutoff - window, None)
            frames.append(fresh)
        fresh_all = _concat_tidy(frames)
        _log.debug(
            "%d observations across %d series past the existing data's cutoff",
            len(fresh_all),
            len(wanted),
        )
        return fresh_all


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _raise_for_error(response: requests.Response, redact: Callable[[str], str]) -> None:
    """
    This function turns a non-success answer into the package's exception.

    SWEA answers a bad request with a JSON problem object (``title``,
    ``status``, ``detail``); the API gateway answers a refused call with
    ``{"statusCode": ..., "message": ...}``.

    Args:
        response: The failed response.
        redact: Masks the API key in the detail and the URL.

    Raises:
        RateLimitExceededError: If the call limit or quota is used up.
        RiksbankHTTPError: Otherwise.
    """
    detail = ""
    try:
        body = response.json()
    except ValueError:
        # An HTML or text error page: keep a short slice, the rest is noise.
        detail = " ".join(response.text.split())[:200]
    else:
        if isinstance(body, dict):
            parts = [body.get(k) for k in ("title", "detail", "message", "errors")]
            detail = " ".join(str(p) for p in parts if p)
        else:
            detail = str(body)[:200]
    detail = redact(detail)
    status = response.status_code
    url = redact(response.url)
    if status == _TOO_MANY or (status == _FORBIDDEN and "quota" in detail.lower()):
        hint = (
            " The anonymous limit is 5 calls a minute and 1,000 a day; a free API "
            f"key (set {API_KEY_ENV}) allows 200 a minute."
        )
        raise RateLimitExceededError(status, url, detail + hint)
    if status == _UNAUTHORIZED:
        detail = f"{detail} Check the API key ({API_KEY_ENV}).".strip()
    raise RiksbankHTTPError(status, url, detail)


def _raise_no_forecasts(
    error: RiksbankHTTPError, series: str | None, policy_round: str | None
) -> NoReturn:
    """
    This function says what is unknown when the forecasts request finds nothing (HTTP 404).

    Args:
        error: The refused request.
        series: The series asked for, if any.
        policy_round: The round asked for, if any.

    Raises:
        SeriesNotFoundError: For a series alone.
        RiksbankHTTPError: With a round: it names what may be wrong.
    """
    if policy_round is None and series is not None:
        raise SeriesNotFoundError([series]) from None
    wanted = f"series {series} or " if series is not None else ""
    hint = (
        f"Unknown {wanted}policy round {policy_round} "
        "(see forecast_series() and policy_rounds())."
    )
    detail = f"{error.detail} {hint}".strip()
    raise RiksbankHTTPError(error.status_code, error.url, detail) from None


def _as_list(payload: Any) -> list[dict[str, Any]]:
    """
    This function checks that a payload is a list of objects (``None`` counts as empty).

    Args:
        payload: The decoded JSON, or ``None`` for no content.

    Returns:
        The payload, typed as a list of objects.

    Raises:
        ValueError: If it is not a list of objects.
    """
    if payload is None:
        return []
    if isinstance(payload, list) and all(isinstance(i, dict) for i in payload):
        return payload
    msg = f"Unexpected Riksbank response: expected a list of objects, got {type(payload).__name__}."
    raise ValueError(msg)


def _as_dict(payload: Any) -> dict[str, Any]:
    """
    This function checks that a payload is one object.

    Args:
        payload: The decoded JSON.

    Returns:
        The payload, typed as an object.

    Raises:
        ValueError: If it is not an object.
    """
    if isinstance(payload, dict):
        return payload
    msg = f"Unexpected Riksbank response: expected an object, got {type(payload).__name__}."
    raise ValueError(msg)


def _normalise_ids(series_ids: str | Iterable[str]) -> list[str]:
    """
    This function turns a series argument into a list of distinct upper-case identifiers.

    Args:
        series_ids: One identifier, a comma-separated string, or an iterable.

    Returns:
        The identifiers, stripped and upper-cased, without duplicates, in
        their first order.

    Raises:
        ValueError: If no identifier is given.
    """
    raw = (
        series_ids.split(",")
        if isinstance(series_ids, str)
        else [str(c) for c in series_ids]
    )
    wanted = list(dict.fromkeys(c.strip().upper() for c in raw if c.strip()))
    if not wanted:
        msg = "Give at least one Riksbank series identifier."
        raise ValueError(msg)
    return wanted


def _one_id(identifier: str) -> str:
    """
    This function reads the argument of a method that takes a single identifier.

    Args:
        identifier: The identifier, in any case.

    Returns:
        It, stripped and upper-cased.

    Raises:
        ValueError: If several are given: the others would be lost.
    """
    names = _normalise_ids(identifier)
    if len(names) > 1:
        msg = f"This call takes one identifier, got {', '.join(names)}; call it once for each."
        raise ValueError(msg)
    return names[0]


def _segment(value: str) -> str:
    """
    This function percent-encodes a value for use as one path segment.

    Args:
        value: The raw text.

    Returns:
        The text with every reserved character (``/`` included) encoded.
    """
    return quote(value, safe="")


def _today(now: dt.datetime | None = None) -> dt.date:
    """
    This function returns the current day in Sweden, the service's "today".

    Args:
        now: An aware moment to convert instead of the current one.

    Returns:
        The calendar date in Stockholm at that moment.
    """
    return (now or dt.datetime.now(dt.UTC)).astimezone(_TIME_ZONE).date()


def _first_day(label: str | None) -> dt.date | None:
    """
    This function returns the first day of a date or period label.

    Args:
        label: ``"2024"``, ``"2024-Q2"``, ``"2024-06"``, ``"2024-06-15"``, or
            ``None``.

    Returns:
        The first day, or ``None``.
    """
    if label is None:
        return None
    return period_start(str(label)).date()


def _last_day(label: str | None) -> dt.date | None:
    """
    This function returns the last day a date or period label covers.

    A full date is itself; a year, quarter or month ends the day before the
    next one starts.

    Args:
        label: A date or period label, or ``None``.

    Returns:
        The last day, or ``None``.
    """
    if label is None:
        return None
    text = str(label)
    bound = period_end(text)
    if bound == period_start(text):
        return bound.date()
    return (bound - pd.Timedelta(days=1)).date()


def _refuse_exchanged(start: str | None, end: str | None) -> None:
    """
    This function refuses to write a file for a range that ends before it starts.

    Reading such a range gives an empty frame; writing it would replace an
    existing file with a header.

    Args:
        start: First date or period, or ``None``.
        end: Last date or period, which covers all of it, or ``None``.

    Raises:
        ValueError: If ``start`` lies after the last day of ``end``.
    """
    low, high = _first_day(start), _last_day(end)
    if low is not None and high is not None and low > high:
        msg = f"start ({start}) is after end ({end}); no file was written."
        raise ValueError(msg)


def _first_week(label: str | None, day: dt.date | None) -> dt.date | None:
    """
    This function returns the day that weekly aggregates from ``label`` start on.

    The service leaves out a week that a bound cuts. A year, quarter or month
    therefore starts on the Monday of its first ISO week, the one with its
    first Thursday; a day stays as it is, with a warning when it cuts a week.

    Args:
        label: A date or period label, or ``None``.
        day: Its first day (:func:`_first_day`).

    Returns:
        The day to ask from, or ``None``.
    """
    if day is None:
        return None
    if day != _last_day(label):
        return day + dt.timedelta(days=(_THURSDAY - day.weekday()) % 7 - _THURSDAY)
    if _MONDAY < day.weekday() < _SATURDAY:
        _warn_of_cut_week("start", day)
    return day


def _last_week(label: str | None, day: dt.date | None) -> dt.date | None:
    """
    This function returns the day that weekly aggregates to ``label`` end on.

    A year, quarter or month ends on the Sunday of its last ISO week, the one
    with its last Thursday (see :func:`_first_week`).

    Args:
        label: A date or period label, or ``None``.
        day: Its last day (:func:`_last_day`).

    Returns:
        The day to ask to, or ``None``.
    """
    if day is None:
        return None
    if day != _first_day(label):
        return day + dt.timedelta(days=_THURSDAY - (day.weekday() - _THURSDAY) % 7)
    if day.weekday() < _FRIDAY:
        _warn_of_cut_week("end", day)
    return day


def _warn_of_cut_week(bound: str, day: dt.date) -> None:
    """
    This function logs that a bound falls inside a week, which weekly aggregates then lack.

    Args:
        bound: ``"start"`` or ``"end"``.
        day: The day it was given as.
    """
    monday = day - dt.timedelta(days=day.weekday())
    _log.warning(
        "Weekly aggregates may lack the week of %s: %s %s falls inside it.",
        monday,
        bound,
        day,
    )


def _iso(day: dt.date | None) -> str:
    """
    This function formats a required date bound.

    Args:
        day: The date.

    Returns:
        ``YYYY-MM-DD``.

    Raises:
        ValueError: If ``day`` is ``None``.
    """
    if day is None:
        msg = "A start date is required."
        raise ValueError(msg)
    return day.isoformat()


def _later(one: dt.date | None, two: dt.date | None) -> dt.date | None:
    """
    This function returns the later of two optional dates.

    Args:
        one: A date or ``None``.
        two: A date or ``None``.

    Returns:
        The later date, the only one given, or ``None``.
    """
    dates = [d for d in (one, two) if d is not None]
    return max(dates) if dates else None


def _haystack(info: SeriesInfo) -> str:
    """
    This function returns the lower-case text a catalogue search looks in.

    Args:
        info: A series.

    Returns:
        Its identifier, descriptions and source.
    """
    parts = (
        info.series_id,
        info.short_description,
        info.mid_description,
        info.long_description,
        info.source,
    )
    return " ".join(parts).lower()


def _series_to_frame(infos: list[SeriesInfo]) -> pd.DataFrame:
    """
    This function builds the catalogue frame.

    Args:
        infos: Series descriptions.

    Returns:
        One row per series (see :meth:`RiksbankClient.series_frame`).
    """
    rows = [
        {col: getattr(i, attr) for attr, col in _SERIES_COLUMNS.items()} for i in infos
    ]
    frame = pd.DataFrame(rows, columns=list(_SERIES_COLUMNS.values()))
    frame["group_id"] = frame["group_id"].astype("Int64")
    for col in ("first_date", "last_date"):
        frame[col] = pd.to_datetime(frame[col]).astype("datetime64[ns]")
    frame["closed"] = frame["closed"].astype(bool)
    return frame


def _flatten_group(
    node: dict[str, Any], parent: int | None, depth: int, out: list[Group]
) -> None:
    """
    This function appends a group and, depth-first, its children to ``out``.

    Args:
        node: One ``GroupHierarchy`` object.
        parent: The enclosing group's identifier.
        depth: The node's distance from the root.
        out: The flattened list being built.
    """
    group_id = int(node["groupId"])
    raw = {k: v for k, v in node.items() if k != "childGroups"}
    out.append(
        Group(
            group_id=group_id,
            name=str(node.get("name") or "").strip(),
            description=str(node.get("description") or "").strip(),
            parent_id=parent,
            depth=depth,
            raw=raw,
        )
    )
    for child in node.get("childGroups") or []:
        _flatten_group(child, group_id, depth + 1, out)


def _dated(frame: pd.DataFrame) -> pd.DataFrame:
    """
    This function types a frame's ``date`` and ``value`` columns.

    Args:
        frame: A frame with ``date`` and ``value`` columns.

    Returns:
        The frame, ``date`` as ``datetime64[ns]`` and ``value`` as ``float64``.
    """
    frame["date"] = pd.to_datetime(frame["date"]).astype("datetime64[ns]")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce").astype("float64")
    return frame


def _concat_tidy(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """
    This function joins tidy frames into one, in the shared shape and order.

    Args:
        frames: Tidy frames (some may be empty).

    Returns:
        One tidy frame (an empty one when there are no rows).
    """
    parts = [f for f in frames if not f.empty]
    if not parts:
        return empty_tidy(TIDY_DIMS)
    return tidy_frame(pd.concat(parts, ignore_index=True), TIDY_DIMS)


def _renamed_rows(stored: pd.DataFrame, names: dict[str, str]) -> pd.DataFrame:
    """
    This function returns the stored rows whose series has another name now, under that name.

    Args:
        stored: The stored rows, in the tidy shape.
        names: The current description of each updated series.

    Returns:
        A copy of those rows with the current description (often none).
    """
    current = stored["series_code"].map(names).astype("string")
    # A blank description comes back from a CSV as a missing one.
    other = current.notna() & (stored["description"].fillna("") != current)
    return stored[other].assign(description=current[other])


def _to_wide(frame: pd.DataFrame, codes: list[str]) -> pd.DataFrame:
    """
    This function pivots a tidy frame to ``date`` plus one column per series code.

    Args:
        frame: A tidy frame.
        codes: The series asked for: each has a column, with or without rows.

    Returns:
        The wide frame, sorted by date.
    """
    if frame.empty:
        no_values = {c: pd.Series(dtype="float64") for c in sorted(codes)}
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]"), **no_values})
    wide = frame.pivot_table(
        index="date",
        columns="series_code",
        values="value",
        aggfunc="first",
        dropna=False,
    )
    wide = wide.reindex(columns=sorted(codes))
    wide.columns = sorted(codes)  # plain text, without the axis name
    return wide.reset_index()


def _swestr_kind(rate_id: str) -> str:
    """
    This function returns the SWESTR path prefix of an identifier.

    Args:
        rate_id: An upper-case identifier.

    Returns:
        ``"avg"`` for a compounded average, ``"index"`` for the index, or
        ``""`` for a rate.
    """
    if rate_id.startswith("SWESTRAVG"):
        return "avg"
    if rate_id.startswith("SWESTRINDEX"):
        return "index"
    return ""


def _swestr_frame(rate_id: str, rows: list[dict[str, Any]]) -> pd.DataFrame:
    """
    This function builds the SWESTR frame.

    Args:
        rate_id: The identifier asked for.
        rows: The service's objects.

    Returns:
        ``date``, ``rate_id``, ``value`` and the other fields the service
        sent, renamed to snake case.
    """
    frame = pd.DataFrame(rows).rename(columns=_SWESTR_COLUMNS)
    if frame.empty:
        return pd.DataFrame(
            {
                "date": pd.Series(dtype="datetime64[ns]"),
                "rate_id": pd.Series(dtype="string"),
                "value": pd.Series(dtype="float64"),
            }
        )
    frame.insert(1, "rate_id", rate_id)
    frame["rate_id"] = frame["rate_id"].astype("string")
    known = [c for c in dict.fromkeys(_SWESTR_COLUMNS.values()) if c in frame.columns]
    extra = [c for c in frame.columns if c not in known and c != "rate_id"]
    frame = frame[["date", "rate_id", *[c for c in known if c != "date"], *extra]]
    frame = _dated(frame.copy())
    if "start_date" in frame.columns:
        frame["start_date"] = pd.to_datetime(frame["start_date"]).astype(
            "datetime64[ns]"
        )
    if "publication_time" in frame.columns:
        frame["publication_time"] = pd.to_datetime(frame["publication_time"], utc=True)
    return frame.sort_values(["date"], kind="stable").reset_index(drop=True)


def _forecast_rows(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    This function flattens the forecast answer into one row per series, round and date.

    Args:
        data: The answer's ``data`` list.

    Returns:
        The rows (see :meth:`RiksbankClient.get_forecasts`).
    """
    rows: list[dict[str, Any]] = []
    for series in data:
        meta = series.get("metadata") or {}
        vintages = series.get("vintages") or []
        if isinstance(vintages, dict):
            # With policy_round_name the service sends that one vintage alone.
            vintages = [vintages]
        for vintage in vintages:
            info = vintage.get("metadata") or {}
            cutoff = info.get("forecast_cutoff_date")
            rows.extend(
                {
                    "series_code": series.get("external_id"),
                    "description": meta.get("description"),
                    "unit": meta.get("unit"),
                    "policy_round": info.get("policy_round"),
                    "forecast_cutoff_date": cutoff,
                    "policy_round_end_date": info.get("policy_round_end_dtm"),
                    "date": obs.get("dt"),
                    "value": obs.get("value"),
                    "is_forecast": bool(cutoff) and str(obs.get("dt")) > str(cutoff),
                }
                for obs in vintage.get("observations") or []
            )
    return rows


def _forecast_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """
    This function types and sorts the forecast rows.

    Args:
        rows: As :func:`_forecast_rows` returns.

    Returns:
        The forecast frame.
    """
    frame = pd.DataFrame(rows, columns=list(_FORECAST_COLUMNS))
    for col in ("date", "forecast_cutoff_date", "policy_round_end_date"):
        frame[col] = pd.to_datetime(frame[col].str[:10]).astype("datetime64[ns]")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce").astype("float64")
    frame["is_forecast"] = frame["is_forecast"].astype(bool)
    return frame.sort_values(
        ["series_code", "policy_round", "date"], kind="stable"
    ).reset_index(drop=True)


def _load_existing(existing: pd.DataFrame | str | Path | None) -> pd.DataFrame:
    """
    This function reads the ``existing`` argument into a tidy frame.

    Args:
        existing: A tidy DataFrame, a CSV path, or ``None``.

    Returns:
        The stored rows in the tidy shape; an empty tidy frame for ``None``
        and for a missing or empty (zero-byte) file.

    Raises:
        ValueError: If a non-empty input lacks a tidy column.
    """
    like = empty_tidy(TIDY_DIMS)
    if existing is None:
        return like
    frame = read_existing(existing, like, value_cols=["value"])
    if frame.empty:
        return like
    missing = {"date", *TIDY_DIMS, "value"} - set(frame.columns)
    if missing:
        msg = f"existing data is missing required column(s): {sorted(missing)}"
        raise ValueError(msg)
    return tidy_frame(frame, TIDY_DIMS)
