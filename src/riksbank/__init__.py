"""This module provides a typed Python wrapper for the Sveriges Riksbank open APIs (SWEA, SWESTR, forecasts)."""

from __future__ import annotations  # For postponed evaluation of annotations

# Re-export the public surface so callers can do `from riksbank import
# RiksbankClient` without reaching into the private submodules.
from riksbank.client import RiksbankClient  # For re-exporting the client
from riksbank.exceptions import (
    BlockedError,  # For re-exporting the blocked-answer error
    RateLimitExceededError,  # For re-exporting the rate-limit error
    RiksbankError,  # For re-exporting the base error
    RiksbankHTTPError,  # For re-exporting the HTTP error
    SeriesNotFoundError,  # For re-exporting the unknown-series error
)
from riksbank.models import (
    Group,  # For re-exporting the group model
    LatestObservation,  # For re-exporting the latest-observation model
    SeriesInfo,  # For re-exporting the series model
)

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff.
__version__ = "0.2.0"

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
