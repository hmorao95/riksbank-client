"""This module holds one live smoke test of the real Riksbank APIs (opt in with ``-m live``)."""

from __future__ import annotations  # For postponed evaluation of annotations

import pytest  # For the live marker

from riksbank import RiksbankClient  # For the client under test


@pytest.mark.live
def test_live_latest_and_swestr():
    """This function checks that the live APIs give the latest EUR rate and the latest SWESTR (2 requests, 12 s apart without a key)."""
    with RiksbankClient() as client:
        latest = client.latest_frame("SEKEURPMI")
        assert len(latest) == 1
        assert 5 < latest["value"].iloc[0] < 20
        swestr = client.swestr_latest()
        assert len(swestr) == 1
