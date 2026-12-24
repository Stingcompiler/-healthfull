"""The temperature log of a store, fridge or freezer (ADR 0037).

Readings are entered by hand. A reading outside the place's limits is an excursion: it
proposes holding the items kept there. Nothing here judges whether a medicine is still good;
that is the pharmacist's decision, following the manufacturer's advice.

A reading never changes. It may be entered after it was taken, and then it is late. The time
nobody read the thermometer is a gap: a power cut is exactly when nobody writes.

Error codes: ``TEMPERATURE_INVALID``, ``TEMPERATURE_LIMITS_INVALID``, ``READING_IN_FUTURE``,
``READING_TOO_OLD``, ``CHECK_INTERVAL_INVALID``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

from domain.audit import require_aware
from domain.errors import DomainError

__all__ = [
    "LATE_AFTER",
    "MAX_AGE",
    "MAX_C",
    "MIN_C",
    "Breach",
    "Gap",
    "Limits",
    "check_interval",
    "check_read_at",
    "is_late",
    "log_gaps",
    "temperature",
]

#: What a thermometer in a store can show (ultra-cold freezers to a store without power in
#: summer). Anything else is a slip of the finger.
MIN_C = Decimal("-90.0")
MAX_C = Decimal("70.0")
#: A reading written down more than this after it was taken is marked late.
LATE_AFTER = timedelta(minutes=30)
#: A paper log can be copied in afterwards, but a reading of last year is a wrong date.
MAX_AGE = timedelta(days=31)
MAX_INTERVAL_HOURS = 7 * 24


def temperature(value: Decimal) -> Decimal:
    """``value`` in Celsius with one decimal (``TEMPERATURE_INVALID`` otherwise)."""
    if not isinstance(value, Decimal) or not value.is_finite() or not MIN_C <= value <= MAX_C:
        raise DomainError(
            "TEMPERATURE_INVALID",
            "Not a temperature a store can have",
            min=str(MIN_C),
            max=str(MAX_C),
        )
    exact = value.quantize(Decimal("0.1"))
    if exact != value:
        raise DomainError(
            "TEMPERATURE_INVALID", "One decimal at most", min=str(MIN_C), max=str(MAX_C)
        )
    return exact


class Breach(StrEnum):
    BELOW = "below"
    ABOVE = "above"


@dataclass(frozen=True, slots=True)
class Limits:
    """The lowest and highest temperature allowed; both are still inside."""

    low: Decimal
    high: Decimal

    def __post_init__(self) -> None:
        if temperature(self.low) >= temperature(self.high):
            raise DomainError(
                "TEMPERATURE_LIMITS_INVALID", "The lower limit must be below the upper one"
            )

    def breach(self, value: Decimal) -> Breach | None:
        if value < self.low:
            return Breach.BELOW
        if value > self.high:
            return Breach.ABOVE
        return None


def check_interval(hours: int | None) -> int | None:
    """How often a place should be read, in hours; None expects nothing and shows no gaps."""
    if hours is None:
        return None
    if isinstance(hours, bool) or not 1 <= hours <= MAX_INTERVAL_HOURS:
        raise DomainError(
            "CHECK_INTERVAL_INVALID", "Between one hour and a week", max=MAX_INTERVAL_HOURS
        )
    return hours


def check_read_at(read_at: datetime, now: datetime) -> datetime:
    """When a reading was taken: not in the future and not older than :data:`MAX_AGE`."""
    require_aware(read_at, "read_at")
    if read_at > now:
        raise DomainError("READING_IN_FUTURE", "A reading cannot be taken in the future")
    if now - read_at > MAX_AGE:
        raise DomainError("READING_TOO_OLD", "The reading is too old", days=MAX_AGE.days)
    return read_at


def is_late(read_at: datetime, recorded_at: datetime) -> bool:
    return recorded_at - read_at > LATE_AFTER


@dataclass(frozen=True, slots=True)
class Gap:
    """Time without a reading, from the last one before it to the next one (or to now)."""

    start: datetime
    end: datetime
    #: Nobody has read it since: the gap is still growing.
    open: bool = False


def _allowed(every_hours: int) -> timedelta:
    # A quarter more than asked: a morning and an evening reading are never exactly 12 hours
    # apart, and a log full of false gaps hides the real one.
    return timedelta(hours=every_hours) * 5 / 4


def log_gaps(
    taken: Iterable[datetime], every_hours: int | None, since: datetime, until: datetime
) -> list[Gap]:
    """The gaps between ``since`` and ``until`` of a place read at ``taken``, oldest first.

    ``since`` counts as a reading: a place set up and never read has a gap from that moment.
    """
    if every_hours is None or until <= since:
        return []
    allowed = _allowed(every_hours)
    times = sorted({since, *(t for t in taken if since < t <= until)})
    gaps = [Gap(a, b) for a, b in pairwise(times) if b - a > allowed]
    if until - times[-1] > allowed:
        gaps.append(Gap(times[-1], until, open=True))
    return gaps
