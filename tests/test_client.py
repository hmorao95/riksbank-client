"""This module tests :class:`riksbank.RiksbankClient` against mocked Riksbank APIs."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For moments around midnight
import json  # For encoding a mocked answer
import re  # For matching the aggregate addresses
from typing import TYPE_CHECKING  # For the request type hint

import pandas as pd  # For expected timestamps, periods and missing values
import pytest  # For approx and raises
import responses  # For mocking the Riksbank APIs

from riksbank import (
    BlockedError,  # For the blocked-answer error
    RateLimitExceededError,  # For the rate-limit error
    RiksbankClient,  # For the client under test
    RiksbankHTTPError,  # For the HTTP error
    SeriesNotFoundError,  # For the unknown-series error
)
from riksbank.client import (
    ANONYMOUS_LIMIT,  # For the anonymous request limit
    KEYED_LIMIT,  # For the keyed request limit
    _last_day,  # For the period end helper
    _normalise_ids,  # For the identifier normaliser
    _segment,  # For the path segment encoder
    _today,  # For the service's current day
)
from tests.conftest import (
    EUR,  # For the EUR series code
    MPD,  # For the forecasts API root
    POLICY,  # For a policy-rate series code
    SWEA,  # For the SWEA API root
    SWESTR,  # For the SWESTR API root
    USD,  # For the USD series code
    add_catalogue,  # For registering the catalogue answer
    add_route,  # For registering mocked answers
    load,  # For loading fixture payloads
    one_round_forecasts,  # For the answer to a single policy round
)

if TYPE_CHECKING:
    import requests  # For the mocked request's type

# -- construction -----------------------------------------------------------


def test_rejects_unknown_language():
    """This function checks that only English and Swedish catalogues exist."""
    with pytest.raises(ValueError, match="lang must be one of"):
        RiksbankClient(lang="de")


def test_api_key_from_environment(monkeypatch):
    """This function checks that the key comes from RIKSBANK_API_KEY and never shows in the repr."""
    monkeypatch.setenv("RIKSBANK_API_KEY", "secret-key-123456")
    client = RiksbankClient()
    assert client.has_api_key
    assert "secret" not in repr(client)
    assert repr(client) == "RiksbankClient(lang='en', api_key=True)"


def test_empty_api_key_means_anonymous(monkeypatch):
    """This function checks that an explicit empty key overrides the environment."""
    monkeypatch.setenv("RIKSBANK_API_KEY", "secret-key-123456")
    assert not RiksbankClient(api_key="").has_api_key


def test_rate_faster_than_limit_is_refused(monkeypatch):
    """This function checks that without a key the limit is 5 calls a minute; asking for more fails."""
    monkeypatch.delenv("RIKSBANK_API_KEY", raising=False)
    with pytest.raises(ValueError, match="exceeds the provider's limit"):
        RiksbankClient(requests_per_second=1.0)


def test_context_manager_closes_own_session():
    """This function checks that a client closes the session it created, not a caller's."""
    import requests  # For the caller's own session

    session = requests.Session()
    with RiksbankClient(session=session) as client:
        assert client._session is session
    client.close()


# -- low level ---------------------------------------------------------------


@responses.activate
def test_anonymous_throttle_spaces_requests(client, sleeps):
    """This function checks that anonymous requests are spaced 12 s apart (5 a minute)."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    add_route(f"{SWEA}/Observations/Latest/{USD}", "latest_sekeurpmi")
    client.get_latest([EUR, USD])
    assert sleeps
    assert sleeps[-1] == pytest.approx(12.0, abs=0.5)


@responses.activate
def test_key_is_sent_in_header_and_speeds_up(sleeps):
    """This function checks that a key goes in Ocp-Apim-Subscription-Key; the keyed limit is 200 a minute."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    add_route(f"{SWEA}/Observations/Latest/{USD}", "latest_sekeurpmi")
    client = RiksbankClient(api_key="secret-key-123456")
    client.get_latest([EUR, USD])
    sent = responses.calls[0].request
    assert sent.headers["Ocp-Apim-Subscription-Key"] == "secret-key-123456"
    assert "secret" not in str(sent.url)
    assert sent.headers["User-Agent"].startswith(
        "Mozilla/5.0 (compatible; riksbank-client/"
    )
    assert max(sleeps) <= 0.31


@responses.activate
def test_too_many_requests_raises_rate_limit_error(client):
    """This function checks that HTTP 429 (after the retries) is a RateLimitExceededError with a hint."""
    add_route(
        f"{SWEA}/Observations/Latest/{EUR}",
        {
            "statusCode": 429,
            "message": "Rate limit is exceeded. Try again in 5 seconds.",
        },
        status=429,
    )
    with pytest.raises(RateLimitExceededError, match="Rate limit is exceeded") as info:
        client.get_latest(EUR)
    assert info.value.status_code == 429
    assert "RIKSBANK_API_KEY" in str(info.value)


@responses.activate
def test_quota_raises_rate_limit_error(client):
    """This function checks that a used-up quota (HTTP 403) is a RateLimitExceededError too."""
    add_route(
        f"{SWEA}/Observations/Latest/{EUR}",
        {"statusCode": 403, "message": "Out of call volume quota."},
        status=403,
    )
    with pytest.raises(RateLimitExceededError):
        client.get_latest(EUR)


@responses.activate
def test_unauthorized_names_the_key():
    """This function checks that HTTP 401 points at the API key setting, without showing the key."""
    add_route(
        f"{SWEA}/Observations/Latest/{EUR}",
        {
            "statusCode": 401,
            "message": "Access denied due to invalid subscription key.",
        },
        status=401,
    )
    client = RiksbankClient(api_key="secret-key-123456")
    with pytest.raises(RiksbankHTTPError, match="RIKSBANK_API_KEY") as info:
        client.get_latest(EUR)
    assert "secret-key" not in str(info.value)


@responses.activate
def test_bad_request_problem_details(client):
    """This function checks that a SWEA 400 carries a problem object; its title and detail are kept."""
    add_catalogue()
    add_route(
        f"{SWEA}/Observations/{EUR}/2026-11-25",
        {"title": "Bad Request", "status": 400, "detail": "Invalid date."},
        status=400,
    )
    with pytest.raises(RiksbankHTTPError, match="Bad Request Invalid date") as info:
        client.get_observations(EUR, start="2026-11-25")
    assert info.value.detail == "Bad Request Invalid date."


@responses.activate
def test_text_error_page_is_summarised(client):
    """This function checks that a non-JSON error keeps a short slice of the text."""
    add_route(f"{SWEA}/Groups", None, status=502)
    responses.replace(
        responses.GET, f"{SWEA}/Groups", body="Bad   gateway\n page", status=502
    )
    with pytest.raises(RiksbankHTTPError, match="Bad gateway page"):
        client.get_groups()


@responses.activate
def test_json_list_error_body(client):
    """This function checks that an error whose body is a JSON list is kept as text."""
    add_route(f"{SWEA}/Groups", ["oops"], status=500)
    with pytest.raises(RiksbankHTTPError, match="oops"):
        client.get_groups()


@responses.activate
def test_html_success_is_a_block_page(client):
    """This function checks that an HTML page instead of JSON raises BlockedError (no bypass attempt)."""
    responses.add(
        responses.GET,
        f"{SWEA}/Groups",
        body="<html>challenge</html>",
        content_type="text/html",
    )
    with pytest.raises(BlockedError, match="HTML page"):
        client.get_groups()


@responses.activate
def test_non_json_success_is_an_error(client):
    """This function checks that a success body that is not JSON raises ValueError."""
    responses.add(
        responses.GET, f"{SWEA}/Groups", body="nope", content_type="text/plain"
    )
    with pytest.raises(ValueError, match="not JSON"):
        client.get_groups()


@responses.activate
def test_unexpected_shapes(client):
    """This function checks that a list where an object is expected, and the reverse, are errors."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", [{"date": "2026-12-11"}])
    with pytest.raises(ValueError, match="expected an object"):
        client.get_latest(EUR)
    add_route(f"{SWEA}/Observations/Latest/ByGroup/130", {"x": 1})
    with pytest.raises(ValueError, match="expected a list"):
        client.latest_by_group(130)


@responses.activate
def test_cache_is_opt_in(tmp_path, monkeypatch):
    """This function checks that with a cache folder, a repeated request is answered from disk."""
    monkeypatch.delenv("RIKSBANK_API_KEY", raising=False)
    add_route(f"{SWEA}/Groups", "groups_en")
    client = RiksbankClient(cache_dir=tmp_path / "cache")
    client.get_groups()
    client.get_groups()
    assert len(responses.calls) == 1


@responses.activate
def test_answers_without_data_are_not_cached(tmp_path):
    """This function checks that HTTP 204, a SWESTR 404, an HTML page and a non-JSON body are asked again."""
    add_route(f"{SWEA}/Observations/Latest/NOPE", None, status=204)
    add_route(f"{SWESTR}/SWESTR", None, status=404)
    responses.add(
        responses.GET, f"{SWEA}/Groups", body="<html>x</html>", content_type="text/html"
    )
    responses.add(
        responses.GET, f"{SWEA}/Series", body="nope", content_type="text/plain"
    )
    client = RiksbankClient(cache_dir=tmp_path / "cache")
    for _ in range(2):
        with pytest.raises(SeriesNotFoundError):
            client.get_latest("NOPE")
        assert client.get_swestr(start="2026-12-01").empty
        with pytest.raises(BlockedError):
            client.get_groups()
        with pytest.raises(ValueError, match="not JSON"):
            client.get_series()
    assert len(responses.calls) == 8
    assert not list((tmp_path / "cache").glob("*.json"))


@responses.activate
def test_swea_not_found_is_an_error(client):
    """This function checks that a 404 where SWEA always has data is a RiksbankHTTPError."""
    add_route(f"{SWEA}/Groups", {"statusCode": 404, "message": "Not found"}, status=404)
    with pytest.raises(RiksbankHTTPError, match="Not found") as info:
        client.get_groups()
    assert info.value.status_code == 404


@responses.activate
def test_own_user_agent_through_a_callers_session():
    """This function checks that the client's User-Agent is sent even when the caller's session has one."""
    import requests  # For the caller's session with its own User-Agent

    add_route(f"{SWEA}/Groups", "groups_en")
    session = requests.Session()
    session.headers["User-Agent"] = "my-app/1.0"
    RiksbankClient(session=session).get_groups()
    sent = responses.calls[0].request.headers
    assert sent["User-Agent"].startswith("Mozilla/5.0 (compatible; riksbank-client/")
    assert sent["Accept"] == "application/json"


def test_repr_without_a_key():
    """This function checks that the repr shows the language and whether a key is set."""
    assert repr(RiksbankClient(lang="sv")) == "RiksbankClient(lang='sv', api_key=False)"


def test_throttles_by_access_level():
    """This function checks that keyed and anonymous clients use their own limit and throttle history."""
    anonymous = RiksbankClient()
    keyed = RiksbankClient(api_key="secret-key-123456")
    assert anonymous._throttle.limit is ANONYMOUS_LIMIT
    assert keyed._throttle.limit is KEYED_LIMIT
    assert anonymous._throttle_key() == "api.riksbank.se"
    assert keyed._throttle_key() == "api.riksbank.se-key"
    assert anonymous._throttle._state is not keyed._throttle._state
    other = RiksbankClient(base_url="http://localhost:8080/")
    assert other._throttle_key() == "localhost:8080"


# -- catalogue ----------------------------------------------------------------


@responses.activate
def test_series_catalogue(client):
    """This function checks that the catalogue becomes SeriesInfo models and is fetched once."""
    add_catalogue()
    infos = client.get_series()
    assert [i.series_id for i in infos][:2] == [POLICY, "SECBDEPOEFF"]
    eur = client.get_series_info("sekeurpmi")
    assert eur.description == "EUR Euroland, euro"
    assert eur.source == "Sveriges Riksbank"
    assert eur.group_id == 130
    assert str(eur.first_date) == "1993-01-04"
    assert not eur.closed
    assert len(responses.calls) == 1


@responses.activate
def test_series_frame_and_group(client):
    """This function checks that the catalogue frame has typed columns; a group asks Series/ByGroup."""
    add_route(
        f"{SWEA}/Series/ByGroup/130",
        [s for s in load("series_en") if s["groupId"] == 130],
        params={"language": "en"},
    )
    frame = client.series_frame(130)
    assert frame["series_code"].tolist() == [EUR, "SEKNOKPMI", USD]
    assert str(frame["first_date"].dtype) == "datetime64[ns]"
    assert str(frame["group_id"].dtype) == "Int64"


@responses.activate
def test_swedish_catalogue():
    """This function checks that lang="sv" asks for the Swedish catalogue."""
    add_route(f"{SWEA}/Series", "series_en", params={"language": "sv"})
    client = RiksbankClient(lang="SV", api_key="")
    assert len(client.get_series()) == 6


@responses.activate
def test_search_series(client):
    """This function checks that every word must match; closed series can be left out."""
    add_catalogue()
    assert client.search_series("Marginal")["series_code"].tolist() == ["SECBMARGEFF"]
    assert client.search_series("rate")["series_code"].tolist() == [
        POLICY,
        "SECBDEPOEFF",
        "SECBMARGEFF",
    ]
    assert (
        "SECBMARGEFF"
        not in client.search_series("rate", include_closed=False)[
            "series_code"
        ].tolist()
    )
    assert client.search_series("euro euroland")["series_code"].tolist() == [EUR]
    assert client.search_series("nothing-like-this").empty


@responses.activate
def test_groups_are_flattened(client):
    """This function checks that the tree comes back depth-first with parents and depths."""
    add_route(f"{SWEA}/Groups", "groups_en", params={"language": "en"})
    frame = client.groups_frame()
    assert frame["group_id"].tolist() == [1, 11, 130, 131, 137, 2]
    assert pd.isna(frame["parent_id"].iloc[0])
    assert frame["parent_id"].iloc[1:].tolist() == [1, 11, 11, 1, 137]
    assert frame["depth"].tolist() == [0, 1, 2, 2, 1, 2]
    groups = client.get_groups()
    assert groups[2].name == "Currencies against Swedish kronor"
    assert "childGroups" not in groups[0].raw


@responses.activate
def test_groups_as_list(client):
    """This function checks that a list of roots is accepted too."""
    add_route(f"{SWEA}/Groups", [load("groups_en")])
    assert len(client.get_groups()) == 6


# -- latest ---------------------------------------------------------------------


@responses.activate
def test_latest(client):
    """This function checks that there is one Observations/Latest request per series; identifiers are upper-cased."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    frame = client.latest_frame("sekeurpmi")
    assert frame.to_dict("records") == [
        {"series_code": EUR, "date": pd.Timestamp("2026-12-11"), "value": 11.2785}
    ]


@responses.activate
def test_latest_unknown_series(client):
    """This function checks that HTTP 204 (no content) for an unknown series raises SeriesNotFoundError."""
    add_route(f"{SWEA}/Observations/Latest/{EUR}", "latest_sekeurpmi")
    add_route(f"{SWEA}/Observations/Latest/NOPE", None, status=204)
    with pytest.raises(SeriesNotFoundError, match="NOPE") as info:
        client.get_latest([EUR, "nope"])
    assert info.value.codes == ("NOPE",)


@responses.activate
def test_latest_by_group(client):
    """This function checks that one request gives every series of a group."""
    add_route(f"{SWEA}/Observations/Latest/ByGroup/130", "latest_by_group")
    frame = client.latest_by_group(130)
    assert frame["series_code"].tolist() == [EUR, USD]
    assert frame["value"].dtype == "float64"


# -- observations ------------------------------------------------------------------


@responses.activate
def test_observations_tidy(client):
    """This function checks that observations come back in the tidy shape with the mid description."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25", "obs_sekeurpmi")
    frame = client.get_observations(EUR, start="2026-11-25")
    assert frame.columns.tolist() == [
        "date",
        "series_code",
        "description",
        "value",
        "unit",
    ]
    assert len(frame) == 13
    assert frame["description"].iloc[0] == "EUR Euroland, euro"
    assert frame["value"].iloc[-1] == pytest.approx(11.2785)
    assert frame["unit"].isna().all()
    assert str(frame["date"].dtype) == "datetime64[ns]"


@responses.activate
def test_observations_end_bound_and_default_start(client):
    """This function checks that no start means the series' first date; a period end covers its last day."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/1993-01-04/2026-11-30", "obs_sekeurpmi")
    client.get_observations(EUR, end="2026-11")
    assert len(responses.calls) == 2


@responses.activate
def test_observations_start_before_first_date(client):
    """This function checks that a start before the series begins is moved to its first date."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/1993-01-04/1993-12-31", [])
    assert client.get_observations(EUR, start="1900", end="1993").empty


def test_observations_empty_range_sends_nothing(client):
    """This function checks that a start after the end gives an empty frame without asking for data."""
    with responses.RequestsMock() as mocked:
        mocked.add(
            responses.GET,
            f"{SWEA}/Series",
            json=load("series_en"),
        )
        frame = client.get_observations(EUR, start="2026-12-11", end="2026-12-01")
    assert frame.empty


@responses.activate
def test_observations_no_content(client):
    """This function checks that HTTP 204 for a known series means no data in the range."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-12-12", None, status=204)
    assert client.get_observations(EUR, start="2026-12-12").empty


@responses.activate
def test_observations_unknown_series(client):
    """This function checks that an identifier missing from the catalogue fails before any data request."""
    add_catalogue()
    with pytest.raises(SeriesNotFoundError, match="NOPE"):
        client.get_observations([EUR, "NOPE"])
    assert len(responses.calls) == 1


@responses.activate
def test_observations_wide_and_polars(client):
    """This function checks that wide=True pivots per series; as_polars=True returns polars."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25", "obs_sekeurpmi")
    usd = [{"date": r["date"], "value": r["value"] - 1} for r in load("obs_sekeurpmi")]
    add_route(f"{SWEA}/Observations/{USD}/2026-11-25", usd)
    wide = client.get_observations([EUR, USD], start="2026-11-25", wide=True)
    assert wide.columns.tolist() == ["date", EUR, USD]
    assert len(wide) == 13
    polars = client.get_observations(EUR, start="2026-11-25", as_polars=True)
    assert polars.shape == (13, 5)


@responses.activate
def test_wide_keeps_a_series_without_values(client):
    """This function checks that each requested series has a column, empty when it has no value in the range."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-11-25", "obs_sekeurpmi")
    add_route(f"{SWEA}/Observations/{USD}/2026-11-25", None, status=204)
    wide = client.get_observations([USD, EUR], start="2026-11-25", wide=True)
    assert wide.columns.tolist() == ["date", EUR, USD]
    assert len(wide) == 13
    assert wide[USD].isna().all()
    assert wide.dtypes[USD] == "float64"
    assert wide.columns.name is None


@responses.activate
def test_wide_of_nothing(client):
    """This function checks that an empty result pivots to no rows, with the date and the requested series as columns."""
    add_catalogue()
    add_route(f"{SWEA}/Observations/{EUR}/2026-12-12", None, status=204)
    wide = client.get_observations(EUR, start="2026-12-12", wide=True)
    assert wide.empty
    assert wide.columns.tolist() == ["date", EUR]
    assert wide.dtypes.astype(str).tolist() == ["datetime64[ns]", "float64"]


def test_no_identifiers():
    """This function checks that an empty identifier list is an error."""
    with pytest.raises(ValueError, match="at least one"):
        _normalise_ids(" , ")


@pytest.mark.parametrize("two", [f"{EUR},{USD}", [EUR, USD], (EUR, USD)])
def test_methods_for_one_identifier_refuse_two(client, two):
    """This function checks that the methods for one series do not drop the others: they refuse them unasked."""
    calls = [
        lambda: client.get_series_info(two),
        lambda: client.get_aggregates(two, "M", start="2026"),
        lambda: client.get_cross_rates(two, "SEKNOKPMI", start="2026"),
        lambda: client.get_cross_rates("SEKNOKPMI", two, start="2026"),
        lambda: client.get_swestr(two),
        lambda: client.swestr_latest(two),
    ]
    with responses.RequestsMock():
        for call in calls:
            with pytest.raises(ValueError, match=f"one identifier.*{EUR}, {USD}"):
                call()


@responses.activate
def test_one_identifier_may_be_written_twice(client):
    """This function checks that a list of one, or the same identifier twice, still counts as one."""
    add_catalogue()
    assert client.get_series_info([EUR]).series_id == EUR
    assert client.get_series_info(f"{EUR}, sekeurpmi").series_id == EUR


def test_path_segments_are_encoded():
    """This function checks that a slash in an identifier cannot change the path."""
    assert _segment("A/B C") == "A%2FB%20C"


def test_last_day_of_periods():
    """This function checks that a period ends on its last day; a date is itself."""
    assert str(_last_day("2024")) == "2024-12-31"
    assert str(_last_day("2024-Q1")) == "2024-03-31"
    assert str(_last_day("2024-02")) == "2024-02-29"
    assert str(_last_day("2024-02-10")) == "2024-02-10"


# -- aggregates, cross rates, calendar -------------------------------------------


@responses.activate
def test_aggregates(client):
    """This function checks that monthly aggregates are renamed and dated."""
    add_catalogue()
    add_route(
        f"{SWEA}/ObservationAggregates/{EUR}/M/2026-09-01/2026-12-11", "agg_sekeurpmi_m"
    )
    frame = client.get_aggregates(EUR, "m", start="2026-09", end="2026-12-11")
    assert frame.columns.tolist() == [
        "series_code",
        "year",
        "period",
        "start",
        "end",
        "average",
        "min",
        "max",
        "ultimo",
        "observation_count",
    ]
    assert frame["period"].tolist() == [9, 10, 11]
    assert frame["series_code"].iloc[0] == EUR
    assert str(frame["start"].dtype) == "datetime64[ns]"


def _aggregates_service(monkeypatch: pytest.MonkeyPatch, today: str) -> None:
    """This function serves aggregates, on ``today``, as the service does: a period that a bound cuts is left out."""
    monkeypatch.setattr("riksbank.client._today", lambda: dt.date.fromisoformat(today))

    def answer(request: requests.PreparedRequest) -> tuple[int, dict[str, str], str]:
        """This function answers with the periods that lie wholly between the two dates."""
        code, low, high = str(request.url).split("/")[-3:]
        rows = []
        for period in pd.period_range(low, high, freq=code):
            first, last = period.start_time.date(), period.end_time.date()
            if str(first) < low or str(last) > high:
                continue
            week = first.isocalendar()
            number = {
                "W": week.week,
                "M": first.month,
                "Q": (first.month + 2) // 3,
                "Y": 1,
            }[code]
            rows.append(
                {
                    "year": week.year if code == "W" else first.year,
                    "seqNr": number,
                    "from": str(first),
                    "to": str(last),
                    "average": 1.0,
                }
            )
        return 200, {"Content-Type": "application/json"}, json.dumps(rows)

    responses.add_callback(
        responses.GET,
        re.compile(f"{SWEA}/ObservationAggregates/{EUR}/.*"),
        callback=answer,
    )


@responses.activate
@pytest.mark.parametrize(
    ("year", "weeks", "asked"),
    [
        (2020, 53, "2019-12-30/2021-01-03"),  # a leap year with 53 weeks
        (2021, 52, "2021-01-04/2022-01-02"),  # 1 January is in week 53 of 2020
        (2024, 52, "2024-01-01/2024-12-29"),  # 1 January is a Monday
        (2025, 52, "2024-12-30/2025-12-28"),  # week 1 begins in 2024
        (2026, 53, "2025-12-29/2027-01-03"),  # week 53 ends in 2027
    ],
)
def test_weekly_aggregates_of_a_year(client, monkeypatch, year, weeks, asked):
    """This function checks that a year has all its ISO weeks, the ones at both turns included, and no other."""
    add_catalogue()
    _aggregates_service(monkeypatch, "2028-01-31")
    frame = client.get_aggregates(EUR, "W", start=str(year), end=str(year))
    assert str(responses.calls[-1].request.url).endswith(f"/W/{asked}")
    assert frame["year"].unique().tolist() == [year]
    assert frame["period"].tolist() == list(range(1, weeks + 1))


@responses.activate
@pytest.mark.parametrize(
    ("code", "parts"),
    [
        ("W", "Y"),
        ("W", "Q"),
        ("W", "M"),
        ("M", "Y"),
        ("M", "Q"),
        ("M", "M"),
        ("Q", "Y"),
        ("Q", "Q"),
        ("Y", "Y"),
    ],
)
def test_aggregates_in_parts_lose_and_repeat_nothing(client, monkeypatch, code, parts):
    """This function checks that years, quarters or months asked one by one add up to one call over all of them."""
    add_catalogue()
    _aggregates_service(monkeypatch, "2028-01-31")
    labels = [
        str(p) if parts != "Q" else f"{p.year}-Q{p.quarter}"
        for p in pd.period_range("2019", "2027-12", freq=parts)
    ]
    whole = client.get_aggregates(EUR, code, start="2019", end="2027")
    found = [client.get_aggregates(EUR, code, start=x, end=x) for x in labels]
    joined = pd.concat([f for f in found if not f.empty], ignore_index=True)
    pd.testing.assert_frame_equal(joined, whole)


@responses.activate
def test_weekly_aggregates_between_days(client, caplog, monkeypatch):
    """This function checks that days are kept as given, with a warning when one of them cuts a week."""
    add_catalogue()
    _aggregates_service(monkeypatch, "2028-01-31")
    frame = client.get_aggregates(EUR, "W", start="2026-01-01", end="2026-01-14")
    assert frame["period"].tolist() == [2]
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 2
    assert "week of 2025-12-29" in warnings[0]
    assert "week of 2026-01-12" in warnings[1]

    caplog.clear()
    frame = client.get_aggregates(EUR, "W", start="2025-12-29", end="2026-01-18")
    assert frame["period"].tolist() == [1, 2, 3]
    client.get_aggregates(EUR, "W", start="2026", end="2026-03")
    client.get_aggregates(EUR, "M", start="2026-01-15", end="2026-03-10")
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


@responses.activate
def test_aggregates_to_a_day_after_today(client, monkeypatch):
    """This function checks that an end after today is asked for as today, which cuts the running period."""
    add_catalogue()
    _aggregates_service(monkeypatch, "2026-12-16")
    for code, asked, last in (
        ("W", "2025-12-29/2026-12-16", 50),
        ("M", "2026-01-01/2026-12-16", 11),
        ("Q", "2026-01-01/2026-12-16", 3),
    ):
        frame = client.get_aggregates(EUR, code, start="2026", end="2026")
        assert str(responses.calls[-1].request.url).endswith(f"/{code}/{asked}")
        assert frame["period"].iloc[-1] == last
    sent = len(responses.calls)
    assert client.get_aggregates(EUR, "W", start="2027", end="2027").empty
    assert len(responses.calls) == sent


@responses.activate
def test_aggregates_open_end_and_empty(client):
    """This function checks that without an end the service runs to today; an empty range sends nothing."""
    add_catalogue()
    add_route(f"{SWEA}/ObservationAggregates/{EUR}/Y/1993-01-04", [])
    assert client.get_aggregates(EUR, "Y").empty
    assert client.get_aggregates(EUR, "Y", start="2026", end="2025").empty


@responses.activate
def test_open_range_from_tomorrow_sends_nothing(client, monkeypatch):
    """This function checks that a range that has not begun is empty, without the request the service refuses."""
    monkeypatch.setattr("riksbank.client._today", lambda: dt.date(2026, 12, 11))
    add_catalogue()
    assert client.get_observations(EUR, start="2026-12-12").empty
    assert client.get_aggregates(EUR, "M", start="2026-12-12").empty
    assert len(responses.calls) == 1  # the catalogue


@pytest.mark.parametrize(
    ("now", "day"),
    [
        ("2026-12-22T22:59:00+00:00", dt.date(2026, 12, 22)),
        ("2026-12-22T23:00:00+00:00", dt.date(2026, 12, 23)),
        ("2026-06-22T22:00:00+00:00", dt.date(2026, 6, 23)),
        ("2026-12-23T07:30:00+09:00", dt.date(2026, 12, 22)),
    ],
)
def test_today_is_the_day_in_sweden(now, day):
    """This function checks that the current day follows Stockholm, in winter and summer time."""
    assert _today(dt.datetime.fromisoformat(now)) == day


def test_aggregates_reject_unknown_code(client):
    """This function checks that only W, M, Q and Y exist."""
    with pytest.raises(ValueError, match="aggregation must be one of"):
        client.get_aggregates(EUR, "D")


@responses.activate
def test_cross_rates(client):
    """This function checks that the cross rate of USD in EUR comes back with one row per date."""
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-01/2026-12-11", "cross_usd_eur")
    frame = client.get_cross_rates(USD, EUR, start="2026-12-01", end="2026-12-11")
    assert frame.columns.tolist() == ["date", "base", "quote", "value"]
    assert len(frame) == 9
    assert frame["value"].iloc[0] == pytest.approx(0.91684)


@responses.activate
def test_cross_rates_open_end(client):
    """This function checks that without an end the interval runs to today."""
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-01", "cross_usd_eur")
    assert len(client.get_cross_rates(USD, EUR, start="2026-12-01")) == 9


@responses.activate
def test_cross_rates_unknown_series(client):
    """This function checks that a mistyped currency is an error; the catalogue is read only for an empty answer."""
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-01", "cross_usd_eur")
    add_route(f"{SWEA}/CrossRates/SEKUSD/{EUR}/2026-12-01", None, status=204)
    add_route(f"{SWEA}/CrossRates/{USD}/SEKEUR/2026-12-01", None, status=204)
    add_catalogue()
    assert len(client.get_cross_rates(USD, EUR, start="2026-12-01")) == 9
    assert len(responses.calls) == 1
    with pytest.raises(SeriesNotFoundError, match="SEKUSD") as info:
        client.get_cross_rates("SEKUSD", EUR, start="2026-12-01")
    assert info.value.codes == ("SEKUSD",)
    assert len(responses.calls) == 3
    with pytest.raises(SeriesNotFoundError, match="SEKEUR"):
        client.get_cross_rates(USD, "SEKEUR", start="2026-12-01")
    assert len(responses.calls) == 4  # the catalogue is kept


@responses.activate
def test_cross_rates_without_data_are_empty(client):
    """This function checks that two known currencies without a value in the range give an empty frame."""
    add_route(f"{SWEA}/CrossRates/{USD}/{EUR}/2026-12-12", None, status=204)
    add_catalogue()
    frame = client.get_cross_rates(USD, EUR, start="2026-12-12")
    assert frame.empty
    assert frame.columns.tolist() == ["date", "base", "quote", "value"]


def test_cross_rates_need_a_start(client):
    """This function checks that the start date is required."""
    with pytest.raises(ValueError, match="start date is required"):
        client.get_cross_rates(USD, EUR, start=None)


@responses.activate
def test_calendar_days(client):
    """This function checks that banking days are typed and renamed."""
    add_route(f"{SWEA}/CalendarDays/2026-12-24/2026-12-31", "calendar_days")
    frame = client.calendar_days("2026-12-24", "2026-12-31")
    assert frame.columns.tolist() == [
        "date",
        "bank_day",
        "week_year",
        "week",
        "quarter",
        "ultimo",
    ]
    assert frame["bank_day"].tolist() == [False, True]
    add_route(f"{SWEA}/CalendarDays/2026-12-24", "calendar_days")
    assert len(client.calendar_days("2026-12-24")) == 2


# -- SWESTR -----------------------------------------------------------------------


@responses.activate
def test_swestr_range(client):
    """This function checks that SWESTR over a period comes with its percentiles and volumes."""
    add_route(
        f"{SWESTR}/SWESTR",
        "swestr_range",
        params={"fromDate": "2026-12-01", "toDate": "2026-12-31"},
    )
    frame = client.get_swestr(start="2026-12-01", end="2026-12")
    assert frame.columns.tolist()[:3] == ["date", "rate_id", "value"]
    assert "number_of_agents" in frame.columns
    assert frame["value"].tolist() == [1.75, 1.76]
    assert str(frame["publication_time"].dtype).startswith("datetime64")


@responses.activate
def test_swestr_default_start(client):
    """This function checks that without a start, the test values are asked from 2021, the others from the first official rate."""
    for path in ("PRESWESTR", "SWESTR", "avg/SWESTRAVG1M", "index/SWESTRINDEX"):
        add_route(f"{SWESTR}/{path}", None, status=404)
        client.get_swestr(path.rsplit("/", maxsplit=1)[-1])
    starts = [str(c.request.url).rsplit("=", 1)[1] for c in responses.calls]
    assert starts == ["2021-01-01", "2021-09-01", "2021-09-01", "2021-09-01"]


@responses.activate
def test_swestr_all_publications(client):
    """This function checks that all_publications asks the all/ endpoint."""
    add_route(f"{SWESTR}/all/SWESTR", "swestr_range", params={"fromDate": "2026-12-01"})
    assert len(client.get_swestr(start="2026-12-01", all_publications=True)) == 2


@responses.activate
def test_swestr_average_and_index(client):
    """This function checks that averages and the index have their own endpoints."""
    add_route(f"{SWESTR}/avg/SWESTRAVG1M", "swestr_avg1m")
    add_route(f"{SWESTR}/index/SWESTRINDEX", "swestr_index")
    avg = client.get_swestr("swestravg1m", start="2026-12-01")
    assert str(avg["start_date"].dtype) == "datetime64[ns]"
    index = client.get_swestr("SWESTRINDEX", start="2026-12-01")
    assert index["value"].tolist() == [105.5, 105.51]


@responses.activate
def test_swestr_not_found_is_empty(client):
    """This function checks that HTTP 404 ("no entry found") gives an empty frame."""
    add_route(f"{SWESTR}/SWESTR", None, status=404)
    frame = client.get_swestr(start="2030-01-01")
    assert frame.empty
    assert frame.columns.tolist() == ["date", "rate_id", "value"]


@responses.activate
def test_swestr_unknown_identifier(client):
    """This function checks that HTTP 404 for an identifier SWESTR does not have is an error, not an empty frame."""
    add_route(f"{SWESTR}/avg/SWESTRAVG12M", None, status=404)
    add_route(f"{SWESTR}/avg/latest/SWESTRAVG12M", None, status=404)
    add_route(f"{SWESTR}/STIBOR", None, status=404)
    with pytest.raises(SeriesNotFoundError, match="SWESTRAVG12M") as info:
        client.get_swestr("swestravg12m", start="2026-12-01")
    assert info.value.codes == ("SWESTRAVG12M",)
    with pytest.raises(SeriesNotFoundError, match="STIBOR"):
        client.get_swestr("STIBOR", start="2026-12-01")
    with pytest.raises(SeriesNotFoundError, match="SWESTRAVG12M"):
        client.swestr_latest("SWESTRAVG12M")
    assert len(responses.calls) == 3


@responses.activate
def test_swestr_latest_without_a_value_is_empty(client):
    """This function checks that HTTP 404 for a known rate still gives an empty frame."""
    add_route(f"{SWESTR}/latest/SWESTR", None, status=404)
    assert client.swestr_latest().empty


@responses.activate
def test_swestr_identifier_added_later(client):
    """This function checks that a rate the client does not list yet is returned when the service has it."""
    add_route(f"{SWESTR}/avg/SWESTRAVG12M", "swestr_avg1m")
    assert not client.get_swestr("SWESTRAVG12M", start="2026-12-01").empty


@responses.activate
def test_swestr_latest(client):
    """This function checks that the latest publication is one row; averages use avg/latest."""
    add_route(f"{SWESTR}/latest/SWESTR", "swestr_latest")
    add_route(f"{SWESTR}/avg/latest/SWESTRAVG1M", load("swestr_avg1m")[0])
    latest = client.swestr_latest()
    assert latest["alternative_calculation"].tolist() == [True]
    assert client.swestr_latest("SWESTRAVG1M")["value"].tolist() == [1.8]


# -- forecasts ----------------------------------------------------------------------


@responses.activate
def test_policy_rounds_and_series(client):
    """This function checks that the rounds and the forecast series are listed."""
    add_route(f"{MPD}/forecasts/policy_rounds", "policy_rounds")
    add_route(f"{MPD}/forecasts/series_ids", "forecast_series_ids")
    assert client.policy_rounds() == ["2026:3", "2026:2", "2026:1"]
    frame = client.forecast_series()
    assert frame["series_code"].tolist() == ["SEQGDPNAASA", "SECPIYYNA"]
    assert str(frame["start_date"].dtype) == "datetime64[ns]"


@responses.activate
def test_forecasts(client):
    """This function checks that vintages flatten to rows; dates after the cut-off are forecasts."""
    add_route(
        f"{MPD}/forecasts",
        "forecasts_gdp",
        params={"series": "SEQGDPNAASA"},
        content_type="",
    )
    frame = client.get_forecasts("seqgdpnaasa")
    assert frame["policy_round"].tolist() == ["2026:2"] * 4 + ["2026:3"] * 4
    latest = frame[frame["policy_round"] == "2026:3"]
    assert latest["is_forecast"].tolist() == [False, False, True, True]
    assert latest["unit"].iloc[0] == "Million, SEK, constant prices"
    assert str(frame["forecast_cutoff_date"].dtype) == "datetime64[ns]"


@responses.activate
def test_forecasts_of_one_round(client):
    """This function checks that one round, sent as a single object instead of a list, gives its rows."""
    add_route(
        f"{MPD}/forecasts",
        one_round_forecasts(),
        params={"series": "SEQGDPNAASA", "policy_round_name": "2026:3"},
        content_type="",
    )
    frame = client.get_forecasts("SEQGDPNAASA", policy_round="2026:3")
    assert frame["policy_round"].tolist() == ["2026:3"] * 4
    assert frame["is_forecast"].tolist() == [False, False, True, True]


@responses.activate
def test_forecasts_of_everything(client):
    """This function checks that without series, one request fetches all of them."""
    add_route(f"{MPD}/forecasts", {"data": []}, params={})
    frame = client.get_forecasts()
    assert frame.empty
    assert "is_forecast" in frame.columns


def _chain_text(error: BaseException | None) -> str:
    """This function joins the texts of an error and of every error behind it."""
    parts = []
    while error is not None:
        parts += [str(error), repr(error)]
        error = error.__cause__ or error.__context__
    return "\n".join(parts)


@responses.activate
def test_forecasts_unknown_series():
    """This function checks that HTTP 404 for a series is a SeriesNotFoundError, without the key anywhere in its chain."""
    add_route(f"{MPD}/forecasts", "forecasts_gdp", params={"series": "SEQGDPNAASA"})
    add_route(f"{MPD}/forecasts", None, status=404, params={"series": "SEQGDPNAAS"})
    client = RiksbankClient(api_key="made-up-key-123456")
    with pytest.raises(SeriesNotFoundError, match="SEQGDPNAAS") as info:
        client.get_forecasts(["SEQGDPNAASA", "seqgdpnaas"])
    assert info.value.codes == ("SEQGDPNAAS",)
    assert "made-up-key" not in _chain_text(info.value)


@responses.activate
@pytest.mark.parametrize(
    ("series", "hint"),
    [
        ("SEQGDPNAASA", "Unknown series SEQGDPNAASA or policy round 1999:1"),
        (None, "Unknown policy round 1999:1"),
    ],
)
def test_forecasts_unknown_round(series, hint):
    """This function checks that with a round, HTTP 404 does not blame a series that may be right."""
    add_route(f"{MPD}/forecasts", None, status=404)
    client = RiksbankClient(api_key="made-up-key-123456")
    with pytest.raises(RiksbankHTTPError, match=hint) as info:
        client.get_forecasts(series, policy_round="1999:1")
    assert info.value.status_code == 404
    assert "made-up-key" not in _chain_text(info.value)


@responses.activate
def test_forecasts_other_errors_pass_through(client):
    """This function checks that another refusal, or a 404 without a series and a round, stays what it is."""
    add_route(f"{MPD}/forecasts", {"message": "Not here"}, status=404, params={})
    add_route(
        f"{MPD}/forecasts",
        {"message": "No"},
        status=400,
        params={"series": "SEQGDPNAASA"},
    )
    with pytest.raises(RiksbankHTTPError, match="Not here") as info:
        client.get_forecasts()
    assert "Unknown" not in str(info.value)
    with pytest.raises(RiksbankHTTPError, match="No") as info:
        client.get_forecasts("SEQGDPNAASA")
    assert info.value.status_code == 400
