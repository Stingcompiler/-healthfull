"""Price lists whose versions start at a moment (FEATURES 5.2, 5.4; invariant 6; ADR 0031).

A price list (cash, or one per payer) has versions. Each version is a complete snapshot of
item prices that takes effect at ``starts_at``: the first moment of a chosen future day, or
the very moment it was created. The version that prices a line is the one with the latest
``starts_at`` at or before the invoice's approval moment; the price is then frozen on the
invoice line. Every moment here is an aware ``datetime`` read from the server's clock.

A bulk percentage update produces the prices of a new version: every (or a chosen subset
of) price is scaled by ``1 + percent/100`` and rounded to a step (e.g. the nearest 5 SDG).

Error codes: ``NO_EFFECTIVE_PRICE_LIST``, ``PRICE_NOT_FOUND``, ``INVALID_PRICE``,
``INVALID_PERCENT``, ``INVALID_ROUNDING_STEP``, ``PRICE_VERSION_BACKDATED``,
``PRICE_VERSION_DATE_TAKEN``, ``PRICE_VERSION_EMPTY``, ``REASON_REQUIRED``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, tzinfo
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext
from enum import StrEnum
from types import MappingProxyType

from domain.errors import DomainError
from domain.money import CENT, HUNDRED, is_money, q

__all__ = [
    "MAX_INCREASE_PERCENT",
    "ItemKey",
    "PriceVersion",
    "RoundMode",
    "RoundingRule",
    "bulk_percentage_update",
    "can_start_today",
    "day_start",
    "effective_version",
    "round_price",
    "start_now",
    "start_on",
    "unit_price",
]

type ItemKey = int | str

#: Upper bound of a bulk increase; a typo such as 1500 instead of 15 is refused.
MAX_INCREASE_PERCENT = Decimal(1000)


class RoundMode(StrEnum):
    HALF_UP = "half_up"
    UP = "up"
    DOWN = "down"


_ROUNDING = {
    RoundMode.HALF_UP: ROUND_HALF_UP,
    RoundMode.UP: ROUND_CEILING,
    RoundMode.DOWN: ROUND_FLOOR,
}


@dataclass(frozen=True, slots=True)
class RoundingRule:
    """Round to a multiple of ``step`` (money, > 0) using ``mode``."""

    step: Decimal = CENT
    mode: RoundMode = RoundMode.HALF_UP

    def __post_init__(self) -> None:
        if not is_money(self.step) or self.step <= 0:
            raise DomainError(
                "INVALID_ROUNDING_STEP",
                "Rounding step must be a positive amount with at most 2 decimals",
                step=str(self.step),
            )


def round_price(amount: Decimal, rule: RoundingRule) -> Decimal:
    """Round a non-negative amount (any precision) to the rule's step."""
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
        raise DomainError("INVALID_PRICE", "Price must be a non-negative number", value=str(amount))
    with localcontext() as ctx:
        ctx.prec = 60
        units = (amount / rule.step).to_integral_value(rounding=_ROUNDING[rule.mode])
        return q(units * rule.step)


def _check_price(key: object, price: Decimal) -> Decimal:
    if not is_money(price) or price < 0:
        raise DomainError(
            "INVALID_PRICE",
            "Prices must be non-negative amounts with at most 2 decimals",
            item=str(key),
            value=str(price),
        )
    return q(price)


def _frozen_prices(prices: Mapping[ItemKey, Decimal]) -> Mapping[ItemKey, Decimal]:
    return MappingProxyType({key: _check_price(key, price) for key, price in prices.items()})


def day_start(day: date, tz: tzinfo) -> datetime:
    """The first moment of ``day`` in the center's time zone."""
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)


def _aware(moment: datetime) -> datetime:
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise TypeError("price versions need an aware datetime, not a date or a naive one")
    return moment


@dataclass(frozen=True, slots=True)
class PriceVersion:
    """One complete snapshot of a price list, in effect from ``starts_at``."""

    version_id: int
    starts_at: datetime
    prices: Mapping[ItemKey, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _aware(self.starts_at)
        object.__setattr__(self, "prices", _frozen_prices(self.prices))


def effective_version(versions: Iterable[PriceVersion], at: datetime) -> PriceVersion:
    """The version with the latest ``starts_at <= at`` (ties: highest ``version_id``).

    Raises:
        DomainError: ``NO_EFFECTIVE_PRICE_LIST`` if no version has started by ``at``.
    """
    _aware(at)
    started = [v for v in versions if v.starts_at <= at]
    if not started:
        raise DomainError(
            "NO_EFFECTIVE_PRICE_LIST", "No price list version is effective", on=at.isoformat()
        )
    return max(started, key=lambda v: (v.starts_at, v.version_id))


def unit_price(versions: Iterable[PriceVersion], item: ItemKey, at: datetime) -> Decimal:
    """Price of ``item`` in the version effective at ``at`` (``PRICE_NOT_FOUND`` if absent)."""
    version = effective_version(versions, at)
    try:
        return version.prices[item]
    except KeyError:
        raise DomainError(
            "PRICE_NOT_FOUND",
            "The item has no price in the effective price list",
            item=item,
            version_id=version.version_id,
        ) from None


def can_start_today(existing: Iterable[PriceVersion], now: datetime) -> bool:
    """Whether a new version may be dated today: only while nothing is effective yet
    (see :func:`start_on`)."""
    return not any(v.starts_at <= now for v in existing)


def _require_free(existing: Iterable[PriceVersion], start: datetime, day: date) -> None:
    if any(v.starts_at == start for v in existing):
        raise DomainError(
            "PRICE_VERSION_DATE_TAKEN",
            "Another version of this price list starts at that time",
            effective_from=day.isoformat(),
        )


def start_on(
    existing: Iterable[PriceVersion],
    effective_from: date,
    now: datetime,
    tz: tzinfo,
    *,
    priced: bool = True,
) -> datetime:
    """The start of a new version dated ``effective_from``: the first moment of that day.

    The day is tomorrow or later, and no other version starts with it. A day that has begun
    is refused: its first moment is in the past, so the version would claim to have been in
    effect while earlier invoices were approved (use :func:`start_now` instead). Only a list
    with nothing effective yet may be dated today: no invoice can have been priced from it.
    Such a version must come with prices (``priced``): it is effective, so read-only, at
    once, and an empty one would leave every service of the list without a price until a
    later version starts.

    Raises:
        DomainError: ``PRICE_VERSION_BACKDATED``, ``PRICE_VERSION_EMPTY``,
            ``PRICE_VERSION_DATE_TAKEN``.
    """
    versions = list(existing)
    today = _aware(now).astimezone(tz).date()
    if effective_from < today or (effective_from == today and not can_start_today(versions, now)):
        raise DomainError(
            "PRICE_VERSION_BACKDATED",
            "A new price list version starts now or on a later day, never in the past",
            effective_from=effective_from.isoformat(),
        )
    if effective_from == today and not priced:
        raise DomainError(
            "PRICE_VERSION_EMPTY",
            "A version in effect at once needs prices; copy another list or start tomorrow",
            effective_from=effective_from.isoformat(),
        )
    start = day_start(effective_from, tz)
    _require_free(versions, start, effective_from)
    return start


def start_now(
    existing: Iterable[PriceVersion],
    now: datetime,
    tz: tzinfo,
    *,
    reason: str,
    priced: bool = True,
) -> datetime:
    """The start of a version that takes effect at once: ``now``, the server's clock.

    Never a moment chosen by the caller's client, so it cannot be backdated: invoices
    approved before it keep their version, later ones are priced from it (invariant 6). The
    change is unplanned, so it needs a ``reason``; and it is read-only at once, so it must
    come with prices.

    Raises:
        DomainError: ``REASON_REQUIRED``, ``PRICE_VERSION_EMPTY``,
            ``PRICE_VERSION_DATE_TAKEN`` (another version starts at this very moment).
    """
    today = _aware(now).astimezone(tz).date()
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "A price change effective now needs a reason")
    if not priced:
        raise DomainError(
            "PRICE_VERSION_EMPTY",
            "A version in effect at once needs prices; copy another list or start tomorrow",
            effective_from=today.isoformat(),
        )
    _require_free(existing, now, today)
    return now


def bulk_percentage_update[K: (int, str)](
    prices: Mapping[K, Decimal],
    percent: Decimal | int,
    rule: RoundingRule | None = None,
    *,
    only: Collection[K] | None = None,
) -> dict[K, Decimal]:
    """Prices for a new version: each price times ``(100 + percent) / 100``, rounded.

    ``percent`` may be negative (a decrease) but must be greater than -100 and at most
    :data:`MAX_INCREASE_PERCENT`. With ``only``, the other prices are copied unchanged.
    """
    if isinstance(percent, bool) or not isinstance(percent, Decimal | int):
        raise TypeError("percent must be Decimal or int")
    p = Decimal(percent)
    if not p.is_finite() or p <= -HUNDRED or p > MAX_INCREASE_PERCENT:
        raise DomainError(
            "INVALID_PERCENT",
            "Percent must be greater than -100 and at most 1000",
            percent=str(p),
        )
    chosen = set(prices) if only is None else set(only)
    missing = chosen - set(prices)
    if missing:
        raise DomainError(
            "PRICE_NOT_FOUND", "Some items are not on this price list", items=sorted(missing)
        )
    rounding = rule or RoundingRule()
    for key, old in prices.items():
        _check_price(key, old)
    out: dict[K, Decimal] = {}
    with localcontext() as ctx:
        ctx.prec = 60
        for key, old in prices.items():
            if key in chosen:
                out[key] = round_price(old * (HUNDRED + p) / HUNDRED, rounding)
            else:
                out[key] = old
    return out
