"""
This module is a runnable tour of riksbank-client (calls the live Riksbank APIs).

Run with ``uv run python examples/quickstart.py``. Without an API key the
client waits 12 s between requests (5 a minute), so this takes about a
minute and a half for its eight requests.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from riksbank import RiksbankClient  # For the client the tour drives

EUR = "SEKEURPMI"  # euro, SEK per EUR, daily
USD = "SEKUSDPMI"  # US dollar, SEK per USD, daily
POLICY = "SECBREPOEFF"  # the Riksbank's policy rate

with RiksbankClient() as client:
    # Search the catalogue for the government bond yields.
    print(client.search_series("government bond 10"))

    # The latest value of every currency against the krona, in one request.
    print(client.latest_by_group(130).head())

    # The policy rate and the euro this year, one column each.
    print(client.get_observations([POLICY, EUR], start="2026", wide=True).tail())

    # Monthly averages of the euro rate.
    print(client.get_aggregates(EUR, "M", start="2026"))

    # The US dollar in euros.
    print(client.get_cross_rates(USD, EUR, start="2026-12-01"))

    # SWESTR this month.
    print(client.get_swestr(start="2026-12-01"))

    # The latest GDP forecast vintage.
    print(client.get_forecasts("SEQGDPNAASA").tail())
