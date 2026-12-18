"""
This module defines typed data models for the Riksbank APIs.

These are thin, immutable views over the JSON the services return. Each model
keeps the raw payload in :attr:`raw` so callers can reach fields that are not
surfaced as attributes.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the observation and catalogue dates
from dataclasses import dataclass, field  # For the frozen model classes
from typing import Any  # For the raw JSON objects the models keep


def api_date(value: object, source: str = "Riksbank") -> dt.date:
    """
    This function reads a service date such as ``2026-12-11`` (or a timestamp) as a date.

    Args:
        value: The date text; only its leading ``YYYY-MM-DD`` is read.
        source: The API named in the error message.

    Returns:
        The calendar date.

    Raises:
        ValueError: If ``value`` does not start with an ISO date.
    """
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        msg = f"Unexpected date in {source} response: {value!r}"
        raise ValueError(msg) from exc


def _text(value: object) -> str:
    """
    This function returns ``value`` as stripped text (``None`` becomes ``""``).

    Args:
        value: A JSON string (or ``None``).

    Returns:
        The text, without surrounding whitespace.
    """
    return str(value).strip() if value is not None else ""


@dataclass(frozen=True)
class SeriesInfo:
    """
    This class holds one SWEA series, as the ``Series`` request describes it.

    Attributes:
        series_id: The series identifier, for example ``SEKEURPMI``.
        short_description: Short name (``EUR``, ``Policy rate``).
        mid_description: Longer name (``EUR Euroland, euro``).
        long_description: Free-text description.
        source: Who produces the data (``Sveriges Riksbank``, ``Refinitiv``,
            ``Nasdaq``, ...). Data the Riksbank only republishes may carry
            the producer's own terms.
        group_id: The group the series belongs to.
        first_date: Date of the first observation.
        last_date: Date of the latest observation.
        closed: Whether the series is discontinued.
        raw: The decoded JSON object.
    """

    series_id: str
    short_description: str
    mid_description: str
    long_description: str
    source: str
    group_id: int | None
    first_date: dt.date | None
    last_date: dt.date | None
    closed: bool
    raw: dict[str, Any] = field(repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SeriesInfo:
        """
        This method builds a :class:`SeriesInfo` from one object of the ``Series`` answer.

        Args:
            data: The decoded JSON object.

        Returns:
            The series description.
        """
        group = data.get("groupId")
        first = data.get("observationMinDate")
        last = data.get("observationMaxDate")
        return cls(
            series_id=_text(data.get("seriesId")),
            short_description=_text(data.get("shortDescription")),
            mid_description=_text(data.get("midDescription")),
            long_description=_text(data.get("longDescription")),
            source=_text(data.get("source")),
            group_id=int(group) if group is not None else None,
            first_date=api_date(first) if first else None,
            last_date=api_date(last) if last else None,
            closed=bool(data.get("seriesClosed")),
            raw=data,
        )

    @property
    def description(self) -> str:
        """This method returns the most informative short name: the mid description, else the short one."""
        return self.mid_description or self.short_description


@dataclass(frozen=True)
class Group:
    """
    This class holds one node of the SWEA group tree.

    Attributes:
        group_id: The group identifier.
        name: The group's name.
        description: Its description (may be empty).
        parent_id: The enclosing group, or ``None`` for the root.
        depth: Distance from the root (the root is ``0``).
        raw: The decoded JSON object, without its ``childGroups``.
    """

    group_id: int
    name: str
    description: str
    parent_id: int | None
    depth: int
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class LatestObservation:
    """
    This class is the latest published observation of a SWEA series.

    Attributes:
        series_id: The series identifier.
        date: Observation date.
        value: The value.
    """

    series_id: str
    date: dt.date
    value: float

    @classmethod
    def from_dict(cls, series_id: str, data: dict[str, Any]) -> LatestObservation:
        """
        This method builds a :class:`LatestObservation` from an ``Observations/Latest`` answer.

        Args:
            series_id: The series asked for (the answer does not repeat it).
            data: The decoded JSON object, ``{"date": ..., "value": ...}``.

        Returns:
            The observation.
        """
        return cls(
            series_id=series_id,
            date=api_date(data.get("date")),
            value=float(data["value"]),
        )
