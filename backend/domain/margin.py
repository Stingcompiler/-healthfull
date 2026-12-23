"""Cost against selling price (FEATURES 8.15, 5.16, 12.15; ADR 0032).

Costs and prices are both per **base unit** (a tablet, a ml): a pack is converted before it
gets here, so like is compared with like. A cost has four decimals, a price two.

* **Profit** of a unit is ``price - cost``.
* **Margin** is the profit as a percentage of the *price*; **markup** is the profit as a
  percentage of the *cost*. Cost 80 sold at 100: margin 20%, markup 25%.
* What is not known is said, never shown as 0% or 100%: a missing price, a missing cost and a
  price of zero are statuses of their own without percentages. A cost of zero is a missing
  cost: opening stock imported without costs and free bonus goods are both stored as zero, and
  neither says what the next box will cost.

A sale's margin (:func:`settle_sale`) sets the frozen money of the units given against the
cost of the batches they came from. It is a snapshot at one moment; a period is the later
snapshot less the earlier one, so periods add up and a past period never changes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from enum import StrEnum

from domain.errors import DomainError
from domain.money import HUNDRED, ZERO, allocate, is_money, q
from domain.pricing import MAX_INCREASE_PERCENT, RoundingRule, RoundMode, round_price

__all__ = [
    "WARNING_STATUSES",
    "Billed",
    "Given",
    "PriceCheck",
    "PriceStatus",
    "SaleShare",
    "blended_cost",
    "check_price",
    "cost_of",
    "known_cost",
    "margin_percent",
    "markup_percent",
    "reference_cost",
    "require_markup",
    "settle_sale",
    "suggested_price",
]

_PRECISION = 60
_TENTH = Decimal("0.1")
_COST_STEP = Decimal("0.0001")


class PriceStatus(StrEnum):
    """What comparing a price with a cost says, worst first within what is known."""

    NO_PRICE = "no_price"
    NO_COST = "no_cost"
    ZERO_PRICE = "zero_price"
    BELOW_COST = "below_cost"
    BELOW_TARGET = "below_target"
    OK = "ok"


#: Selling at such a price loses money on every unit.
WARNING_STATUSES = frozenset({PriceStatus.ZERO_PRICE, PriceStatus.BELOW_COST})


@dataclass(frozen=True, slots=True)
class PriceCheck:
    status: PriceStatus
    #: ``price - cost`` (four decimals), whenever both are known.
    profit: Decimal | None = None
    #: One decimal; ``None`` whenever a percentage would mislead.
    margin_percent: Decimal | None = None
    markup_percent: Decimal | None = None


def _cost(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal):
        raise TypeError(f"cost must be Decimal, got {type(value).__name__}")
    if not value.is_finite() or value < 0:
        raise DomainError("INVALID_COST", "A cost must be a non-negative amount", value=str(value))
    return value


def known_cost(value: Decimal | None) -> Decimal | None:
    """The cost, or ``None`` when none is recorded (zero is "not recorded")."""
    return None if value is None or _cost(value) == 0 else value


def reference_cost(latest: Decimal | None, highest_on_hand: Decimal | None) -> Decimal | None:
    """The cost a price is judged by: the higher of the latest purchase cost (what buying the
    same stock again takes) and the dearest batch still on the shelf."""
    costs = [c for c in (known_cost(latest), known_cost(highest_on_hand)) if c is not None]
    return max(costs) if costs else None


def _percent(part: Decimal, whole: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        value = (part * HUNDRED / whole).quantize(_TENTH, rounding=ROUND_HALF_UP)
    return abs(value) if value == 0 else value  # never "-0.0"


def margin_percent(sales: Decimal, cost: Decimal) -> Decimal | None:
    """Profit as a percentage of sales; ``None`` without positive sales and a positive cost
    (nothing sold, or a period that only holds a correction)."""
    return _percent(sales - cost, sales) if sales > 0 and cost > 0 else None


def markup_percent(price: Decimal, cost: Decimal) -> Decimal | None:
    """Profit as a percentage of the cost; ``None`` without a positive price and cost."""
    return _percent(price - cost, cost) if price > 0 and cost > 0 else None


def require_markup(value: Decimal) -> Decimal:
    """A target markup: above 0% and at most the largest bulk price increase."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise DomainError("INVALID_PERCENT", "The markup must be a number", percent=str(value))
    if not 0 < value <= MAX_INCREASE_PERCENT:
        raise DomainError(
            "INVALID_PERCENT",
            f"The target markup must be above 0 and at most {MAX_INCREASE_PERCENT}",
            percent=str(value),
        )
    return value


def _target(cost: Decimal, markup: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return cost * (HUNDRED + require_markup(markup)) / HUNDRED


def check_price(
    price: Decimal | None, cost: Decimal | None, target_markup: Decimal | None = None
) -> PriceCheck:
    """Judge a selling price by a cost, both per base unit.

    The comparison is exact; only the shown percentages are rounded, so a price a fraction
    below cost is ``BELOW_COST`` even when its margin rounds to 0.0%.
    """
    if price is not None and (not is_money(price) or price < 0):
        raise DomainError("INVALID_PRICE", "Prices are non-negative amounts", value=str(price))
    known = known_cost(cost)
    if price is None:
        return PriceCheck(PriceStatus.NO_PRICE)
    if known is None:
        return PriceCheck(PriceStatus.NO_COST)
    profit = price - known
    if price == 0:
        return PriceCheck(PriceStatus.ZERO_PRICE, profit)
    if profit < 0:
        status = PriceStatus.BELOW_COST
    elif target_markup is not None and price < _target(known, target_markup):
        status = PriceStatus.BELOW_TARGET
    else:
        status = PriceStatus.OK
    return PriceCheck(status, profit, margin_percent(price, known), markup_percent(price, known))


def suggested_price(cost: Decimal, markup: Decimal, step: Decimal) -> Decimal:
    """``cost`` plus the target markup, rounded **up** to ``step``: a price people can pay in
    notes, and never one that misses the target."""
    known = known_cost(cost)
    if known is None:
        raise DomainError("INVALID_COST", "A suggested price needs a cost", value=str(cost))
    return round_price(_target(known, markup), RoundingRule(step, RoundMode.UP))


def blended_cost(on_hand: int, old: Decimal, received: int, new: Decimal) -> Decimal:
    """The cost per base unit of a batch that is received again: the average over the units
    on hand and the units received. A side without a recorded cost does not count, so bonus
    units never make the paid ones look cheaper than buying them again."""
    if on_hand < 0 or received < 0:
        raise DomainError("INVALID_QUANTITY", "Quantities are not negative")
    if known_cost(new) is None or received == 0:
        return old
    if known_cost(old) is None or on_hand == 0:
        return new
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return ((old * on_hand + new * received) / (on_hand + received)).quantize(
            _COST_STEP, rounding=ROUND_HALF_UP
        )


# --- the margin of a sale ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Given:
    """Units of one dispense from one batch, and how many of them came back to stock."""

    units: int
    unit_cost: Decimal | None
    returned: int = 0

    def __post_init__(self) -> None:
        if self.units < 0 or not 0 <= self.returned <= self.units:
            raise DomainError("INVALID_QUANTITY", "At most the units given can come back")


@dataclass(frozen=True, slots=True)
class Billed:
    """A frozen invoice line (``net``: gross less discount) and its approved credit notes."""

    units: int
    net: Decimal
    credited_units: int = 0
    credited_net: Decimal = ZERO

    def __post_init__(self) -> None:
        if self.units <= 0 or not 0 <= self.credited_units <= self.units:
            raise DomainError("INVALID_QUANTITY", "Credited units are at most the billed ones")


@dataclass(frozen=True, slots=True)
class SaleShare:
    """What one billed line contributes to the margin."""

    #: Units both given and still billed.
    units: int = 0
    #: Their money, and the cost it is compared with.
    sales: Decimal = ZERO
    cost: Decimal = ZERO
    #: Money of units whose batch has no recorded cost: outside ``sales``, so it never
    #: passes for pure profit.
    sales_without_cost: Decimal = ZERO


def cost_of(given: Given) -> Decimal:
    """Money the units kept by the patient cost (zero when the batch has no cost). A return
    takes back exactly what its units had added, so a full return leaves nothing."""
    cost = known_cost(given.unit_cost)
    if cost is None:
        return ZERO
    return q(cost * given.units) - q(cost * given.returned)


def settle_sale(given: Sequence[Given], billed: Sequence[Billed]) -> list[SaleShare]:
    """The margin of one sale as it stands, one share per billed line, in order.

    ``given`` are the dispenses of the sale; ``billed`` the invoice line that billed it and,
    after a correction, the lines that replaced it. Money counts only for units already
    given: paid units still on the shelf are not a sale yet, and a credit note of units never
    given takes nothing back here. The cost of the units kept is shared over the lines by
    their units; when a credit note left none (given, credited, not returned) the whole cost
    stays, as the loss it is.
    """
    left = sum(g.units for g in given)
    if not billed or not left:
        return [SaleShare() for _ in billed]
    units: list[int] = []
    money: list[Decimal] = []
    for b in billed:
        open_units = b.units - b.credited_units
        active = min(open_units, left)
        left -= active
        units.append(active)
        net = b.net - b.credited_net
        with localcontext() as ctx:
            ctx.prec = _PRECISION
            money.append(q(net * active / open_units) if active else ZERO)
    total_cost = sum((cost_of(g) for g in given), ZERO)
    weights = units if any(units) else [0] * (len(units) - 1) + [1]
    costs = allocate(total_cost, weights)
    known, unknown = _by_cost(given)
    out = []
    for active, sales, cost in zip(units, money, costs, strict=True):
        with_cost, without = allocate(sales, [known, unknown])
        out.append(SaleShare(active, with_cost, cost, without))
    return out


def _by_cost(given: Iterable[Given]) -> tuple[int, int]:
    """Units with and without a recorded cost: those kept, or all when none was kept."""
    rows = list(given)
    for kept in (True, False):
        known = unknown = 0
        for g in rows:
            n = g.units - g.returned if kept else g.units
            if known_cost(g.unit_cost) is None:
                unknown += n
            else:
                known += n
        if known + unknown:
            return known, unknown
    return 1, 0  # pragma: no cover - a sale with units given always has some
