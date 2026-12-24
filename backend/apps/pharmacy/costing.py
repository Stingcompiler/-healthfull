"""Cost of stock against its selling price, and the cost of what was given (ADR 0032).

What a price earns is judged in :mod:`domain.margin`; here the costs and prices are read, in a
fixed number of queries however many items. All of it is per base unit: ``Batch.unit_cost``,
``GoodsReceiptLine.unit_cost``, ``StockMove.unit_cost`` and the prices of drug and supply
services (a line's quantity is in base units).

Cost is shown only behind ``pharmacy.view`` or a stock and finance report: never add it to a
schema that a doctor, cashier or patient screen reads.

``cost_of_goods`` is the figure a profit and loss statement needs (gap G6).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from django.db.models import DecimalField, F, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.catalog import services as catalog
from apps.catalog.models import PriceList
from apps.core.models import Policy
from apps.pharmacy import holds
from apps.pharmacy.models import (
    Batch,
    DispenseLine,
    DispenseReturn,
    GoodsReceipt,
    GoodsReceiptLine,
    Item,
    ReceiptStatus,
    StockBalance,
)
from domain import margin
from domain.margin import PriceCheck, PriceStatus
from domain.money import ZERO

__all__ = [
    "ItemCost",
    "ItemMargin",
    "ListMargin",
    "PriceTarget",
    "ReceiptWarning",
    "cost_of_goods",
    "given_as_of",
    "item_costs",
    "item_margins",
    "items_below_cost",
    "price_target",
    "receipt_warnings",
]


@dataclass(frozen=True, slots=True)
class PriceTarget:
    """The center's target markup and the note suggested prices are rounded up to."""

    markup: Decimal | None
    step: Decimal

    def suggest(self, cost: Decimal | None) -> Decimal | None:
        """The price that reaches the target; None without a target or a known cost."""
        if self.markup is None or margin.known_cost(cost) is None or cost is None:
            return None
        return margin.suggested_price(cost, self.markup, self.step)


def price_target() -> PriceTarget:
    policy = Policy.load()
    return PriceTarget(policy.target_markup_percent, policy.suggested_price_step)


@dataclass(frozen=True, slots=True)
class ItemCost:
    """What an item costs per base unit; ``None`` means no cost is recorded, never zero."""

    on_hand: int = 0
    latest: Decimal | None = None
    latest_on: date | None = None
    highest_on_hand: Decimal | None = None

    @property
    def reference(self) -> Decimal | None:
        """The cost its prices are judged by: the higher of the two."""
        return margin.reference_cost(self.latest, self.highest_on_hand)


def item_costs(item_ids: Collection[int], *, today: date | None = None) -> dict[int, ItemCost]:
    """Latest purchase cost and dearest usable batch on hand of each item.

    *Latest* is the last posted receipt line with a cost (a free bonus line says nothing), or
    for stock older than receipts the newest batch with one. *On hand* counts usable batches:
    an expired one is never sold and one on hold is not for sale (ADR 0037), so its cost
    judges no price. The latest purchase cost stands: that is still what the item costs.
    """
    ids = set(item_ids)
    on = today or timezone.localdate()
    stock = {
        row["item_id"]: row
        for row in StockBalance.objects.filter(
            item_id__in=ids, qty_base__gt=0, batch__expiry_date__gte=on
        )
        .exclude(pk__in=holds.held_balances().filter(item_id__in=ids).values("pk"))
        .values("item_id")
        .annotate(units=Sum("qty_base"), dearest=Max("batch__unit_cost"))
    }
    latest: dict[int, tuple[Decimal, date | None]] = {
        item_id: (cost, received_on or timezone.localdate(created_at))
        for item_id, cost, received_on, created_at in Batch.objects.filter(
            item_id__in=ids, unit_cost__gt=0
        )
        .order_by("item_id", F("received_on").desc(nulls_last=True), "-id")
        .distinct("item_id")
        .values_list("item_id", "unit_cost", "received_on", "created_at")
    }
    for item_id, cost, posted_at in (
        GoodsReceiptLine.objects.filter(
            item_id__in=ids, unit_cost__gt=0, receipt__status=ReceiptStatus.POSTED
        )
        .order_by("item_id", "-receipt__posted_at", "-id")
        .distinct("item_id")
        .values_list("item_id", "unit_cost", "receipt__posted_at")
    ):
        latest[item_id] = (cost, timezone.localdate(posted_at) if posted_at else None)
    out = {}
    for item_id in ids:
        cost, since = latest.get(item_id, (None, None))
        row = stock.get(item_id)
        out[item_id] = ItemCost(
            on_hand=int(row["units"]) if row else 0,
            latest=cost,
            latest_on=since,
            highest_on_hand=margin.known_cost(row["dearest"]) if row else None,
        )
    return out


@dataclass(frozen=True, slots=True)
class ListMargin:
    """One item's price on one list, judged by its cost."""

    price_list: PriceList
    version_id: int
    price: Decimal | None
    check: PriceCheck
    #: Only where the price misses the target (or the cost): a price that already does better
    #: is never suggested downwards.
    suggested: Decimal | None = None

    @property
    def loses_money(self) -> bool:
        return self.check.status in margin.WARNING_STATUSES


@dataclass(frozen=True, slots=True)
class ItemMargin:
    item: Item
    cost: ItemCost
    lists: Sequence[ListMargin] = field(default_factory=tuple)

    @property
    def losing_lists(self) -> list[PriceList]:
        """Lists that sell the item below its cost (or give it away)."""
        return [row.price_list for row in self.lists if row.loses_money]


def _judge(
    prices: Iterable[catalog.ListPrices], service_id: int, cost: Decimal | None, target: PriceTarget
) -> list[ListMargin]:
    rows = []
    for plist in prices:
        price = plist.prices.get(service_id)
        check = margin.check_price(price, cost, target.markup)
        suggested = None if check.status is PriceStatus.OK else target.suggest(cost)
        rows.append(ListMargin(plist.price_list, plist.version_id, price, check, suggested))
    return rows


def item_margins(
    items: Iterable[Item],
    *,
    at: datetime | None = None,
    prices: Sequence[catalog.ListPrices] | None = None,
) -> list[ItemMargin]:
    """Each item against every active price list, in the order given, in a fixed number of
    queries. ``prices`` are those lists' prices when the caller already read them."""
    rows = list(items)
    moment = at or timezone.now()
    costs = item_costs([it.pk for it in rows], today=timezone.localdate(moment))
    if prices is None:
        prices = catalog.prices_in_effect([it.service_id for it in rows], at=moment)
    target = price_target()
    return [
        ItemMargin(it, costs[it.pk], _judge(prices, it.service_id, costs[it.pk].reference, target))
        for it in rows
    ]


def items_below_cost(*, at: datetime | None = None) -> int:
    """How many active items some active list sells below cost."""
    items = Item.objects.filter(active=True, service__active=True)
    return sum(1 for row in item_margins(items, at=at) if row.losing_lists)


# --- goods receipts -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReceiptWarning:
    """A receipt line that costs more than a list sells it for."""

    line: GoodsReceiptLine
    row: ListMargin


def receipt_warnings(receipt: GoodsReceipt, *, at: datetime | None = None) -> list[ReceiptWarning]:
    """Prices that the receipt's own costs put below cost, list by list. A warning only: the
    receipt posts and the items sell whatever it says."""
    lines = list(receipt.lines.select_related("item").order_by("id"))
    prices = catalog.prices_in_effect([ln.item.service_id for ln in lines], at=at or timezone.now())
    target = price_target()
    return [
        ReceiptWarning(line, row)
        for line in lines
        for row in _judge(prices, line.item.service_id, line.unit_cost, target)
        if row.loses_money
    ]


# --- what was given -------------------------------------------------------------------------


def given_as_of(
    moment: datetime, service_line_ids: Collection[int]
) -> dict[int, list[margin.Given]]:
    """Units each service line was given before ``moment``, at the cost their batch had then,
    with the units returned before ``moment``."""
    lines: dict[int, list[margin.Given]] = {}
    for service_line_id, units, returned, cost in _dispensed(service_line_ids, moment):
        lines.setdefault(service_line_id, []).append(margin.Given(units, cost, returned))
    return lines


def _dispensed(
    service_line_ids: Collection[int], moment: datetime
) -> list[tuple[int, int, int, Decimal]]:
    rows = (
        DispenseLine.objects.filter(
            service_line_id__in=service_line_ids, dispense__dispensed_at__lt=moment
        )
        .annotate(back=_returned_before(moment))
        .order_by("id")
        .values_list("service_line_id", "qty_base", "back", "stock_move__unit_cost")
    )
    return [(sl, int(units), int(back), cost) for sl, units, back, cost in rows]


def _returned_before(moment: datetime) -> Coalesce:
    return Coalesce(
        Sum("returns__qty_base", filter=Q(returns__returned_at__lt=moment)),
        ZERO,
        output_field=DecimalField(max_digits=14, decimal_places=3),
    )


def cost_of_goods(start: datetime, end: datetime) -> Decimal:
    """Cost of the stock patients received in ``[start, end)`` less what they brought back in
    it, by stock date, whether billed or not. Each unit counts at the cost its batch had when
    it left the shelf, so a full return takes back exactly what the dispense had added, and
    periods add up.

    Not in it: expired, damaged and lost stock (adjustments and counts, which have their own
    report) and units whose batch has no recorded cost.
    """
    touched = set(
        DispenseLine.objects.filter(
            dispense__dispensed_at__gte=start, dispense__dispensed_at__lt=end
        ).values_list("pk", flat=True)
    ) | set(
        DispenseReturn.objects.filter(returned_at__gte=start, returned_at__lt=end).values_list(
            "dispense_line_id", flat=True
        )
    )
    total = ZERO
    for units, cost, given_at, before, after in (
        DispenseLine.objects.filter(pk__in=touched)
        .annotate(before=_returned_before(start), after=_returned_before(end))
        .values_list(
            "qty_base", "stock_move__unit_cost", "dispense__dispensed_at", "before", "after"
        )
    ):
        total += margin.cost_of(margin.Given(int(units), cost, int(after)))
        if given_at < start:
            total -= margin.cost_of(margin.Given(int(units), cost, int(before)))
    return total
