"""A typed Python wrapper for the Sveriges Riksbank open APIs (SWEA, SWESTR, forecasts)."""

from __future__ import annotations

# Re-export the public surface so callers can do `from riksbank import
# RiksbankClient` without reaching into the private submodules.
from riksbank.client import RiksbankClient
from riksbank.exceptions import (
    BlockedError,
    RateLimitExceededError,
    RiksbankError,
    RiksbankHTTPError,
    SeriesNotFoundError,
)
from riksbank.models import Group, LatestObservation, SeriesInfo

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff.
__version__ = "0.1.0"

# __all__ defines the supported API and what `from riksbank import *` exposes.
__all__ = [
    "BlockedError",
    "Group",
    "LatestObservation",
    "RateLimitExceededError",
    "RiksbankClient",
    "RiksbankError",
    "RiksbankHTTPError",
    "SeriesInfo",
    "SeriesNotFoundError",
    "__version__",
]
