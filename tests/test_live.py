"""One live smoke test of the real Riksbank APIs (opt in with ``-m live``)."""

from __future__ import annotations

import pytest

from riksbank import RiksbankClient


@pytest.mark.live
def test_live_latest_and_swestr():
    """Live: the latest EUR rate and the latest SWESTR (2 requests, 12 s apart without a key)."""
    with RiksbankClient() as client:
        latest = client.latest_frame("SEKEURPMI")
        assert len(latest) == 1
        assert 5 < latest["value"].iloc[0] < 20
        swestr = client.swestr_latest()
        assert len(swestr) == 1
