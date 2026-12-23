"""Gross margin of drugs and supplies: frozen sales against the cost of the batches given
(FEATURES 12.15, ADR 0032).

A *sale* is a dispensed service line together with the lines that corrected its bill
(``ServiceLine.replaces``): the units left the shelf once, whichever line pays for them. The
rules of one sale are :func:`domain.margin.settle_sale`; a period is each touched sale at its
end less the same sale at its start. So a correction lands in the period it was made in, a
past period never changes, and periods add up.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db import connection
from django.db.models import F, Q, Sum

from apps.billing.models import DocumentStatus, InvoiceLine
from apps.catalog.models import PriceList
from apps.orders.models import ServiceLine
from apps.pharmacy import costing
from apps.pharmacy.models import Item
from apps.reports.kit import (
    Cell,
    Column,
    Filters,
    Metric,
    Report,
    Section,
    as_money,
    capped,
    m,
    name,
    totals,
    window,
)
from domain import margin
from domain.money import ZERO, q

__all__ = ["MarginPeriod", "MarginRow", "gross_margin", "margin_between"]


@dataclass(slots=True)
class MarginRow:
    """What a group of billed lines added to the margin in a period."""

    units: int = 0
    sales: Decimal = ZERO
    cost: Decimal = ZERO
    #: Sales of units whose batch has no recorded cost; not in ``sales``.
    sales_without_cost: Decimal = ZERO

    def add(self, share: margin.SaleShare, sign: int = 1) -> None:
        self.units += sign * share.units
        self.sales += sign * share.sales
        self.cost += sign * share.cost
        self.sales_without_cost += sign * share.sales_without_cost

    def __bool__(self) -> bool:
        return bool(self.units or self.sales or self.cost or self.sales_without_cost)


@dataclass(slots=True)
class MarginPeriod:
    total: MarginRow = field(default_factory=MarginRow)
    by_item: dict[int, MarginRow] = field(default_factory=lambda: defaultdict(MarginRow))
    by_list: dict[int, MarginRow] = field(default_factory=lambda: defaultdict(MarginRow))
    #: Cost of units given (less returned) in the period and still on no invoice at its end:
    #: dispensed on a perform-first authorization. It joins the margin when it is billed.
    cost_not_billed: Decimal = ZERO


#: Every sale with something dispensed, returned, invoiced or credited in the window, as
#: (service line, first line of its sale).
_TOUCHED_SQL = """
WITH RECURSIVE touched AS (
    SELECT dl.service_line_id AS id
      FROM pharmacy_dispenseline dl JOIN pharmacy_dispense d ON d.id = dl.dispense_id
     WHERE d.dispensed_at >= %(start)s AND d.dispensed_at < %(end)s
    UNION
    SELECT dl.service_line_id
      FROM pharmacy_dispensereturn r JOIN pharmacy_dispenseline dl ON dl.id = r.dispense_line_id
     WHERE r.returned_at >= %(start)s AND r.returned_at < %(end)s
    UNION
    SELECT il.service_line_id
      FROM billing_invoiceline il
      JOIN billing_invoice i ON i.id = il.invoice_id
      JOIN orders_serviceline sl ON sl.id = il.service_line_id
     WHERE i.status = 'approved' AND i.approved_at >= %(start)s AND i.approved_at < %(end)s
       AND sl.kind IN ('drug', 'consumable')
    UNION
    SELECT il.service_line_id
      FROM billing_creditnoteline cl
      JOIN billing_creditnote cn ON cn.id = cl.credit_note_id
      JOIN billing_invoiceline il ON il.id = cl.invoice_line_id
      JOIN orders_serviceline sl ON sl.id = il.service_line_id
     WHERE cn.status = 'approved' AND cn.approved_at >= %(start)s AND cn.approved_at < %(end)s
       AND sl.kind IN ('drug', 'consumable')
), up AS (
    SELECT l.id, l.replaces_id FROM orders_serviceline l JOIN touched t ON t.id = l.id
    UNION
    SELECT p.id, p.replaces_id FROM orders_serviceline p JOIN up ON p.id = up.replaces_id
), sale AS (
    SELECT id, id AS root_id FROM up WHERE replaces_id IS NULL
    UNION ALL
    SELECT c.id, sale.root_id FROM orders_serviceline c JOIN sale ON c.replaces_id = sale.id
)
SELECT id, root_id FROM sale ORDER BY root_id, id
"""


@dataclass(frozen=True, slots=True)
class _Bill:
    """An approved invoice line, with its credits before the window's start and end."""

    price_list_id: int
    approved_at: datetime
    before: margin.Billed
    after: margin.Billed


def _amount(row: Mapping[str, object], key: str) -> Decimal:
    value = row[key]
    return value if isinstance(value, Decimal) else ZERO


def _billed(row: Mapping[str, object], when: str) -> margin.Billed:
    """The invoice line with the credits it had ``when``: at the window's "start" or "end"."""
    return margin.Billed(
        units=int(_amount(row, "quantity")),
        net=q(_amount(row, "gross") - _amount(row, "discount")),
        credited_units=int(_amount(row, f"units_{when}")),
        credited_net=q(_amount(row, f"gross_{when}") - _amount(row, f"discount_{when}")),
    )


def _credited(column: str, moment: datetime) -> Sum:
    note = "credit_lines__credit_note"
    approved = {f"{note}__status": DocumentStatus.APPROVED, f"{note}__approved_at__lt": moment}
    return Sum(f"credit_lines__{column}", filter=Q(**approved))


def _bills(line_ids: Collection[int], start: datetime, end: datetime) -> dict[int, _Bill]:
    rows = (
        InvoiceLine.objects.filter(
            service_line_id__in=line_ids,
            invoice__status=DocumentStatus.APPROVED,
            invoice__approved_at__lt=end,
        )
        .annotate(
            at=F("invoice__approved_at"),
            list_id=F("price_list_version__price_list_id"),
            units_start=_credited("quantity", start),
            gross_start=_credited("gross", start),
            discount_start=_credited("discount", start),
            units_end=_credited("quantity", end),
            gross_end=_credited("gross", end),
            discount_end=_credited("discount", end),
        )
        .values()
    )
    return {
        row["service_line_id"]: _Bill(
            row["list_id"], row["at"], _billed(row, "start"), _billed(row, "end")
        )
        for row in rows
    }


def margin_between(start: datetime, end: datetime) -> MarginPeriod:
    """The margin of ``[start, end)`` by item and by price list. A fixed number of queries."""
    with connection.cursor() as cursor:
        cursor.execute(_TOUCHED_SQL, {"start": start, "end": end})
        roots = dict(cursor.fetchall())
    bills = _bills(roots, start, end)
    given0 = costing.given_as_of(start, roots)
    given1 = costing.given_as_of(end, roots)
    services = dict(
        ServiceLine.objects.filter(pk__in=given1).values_list("pk", "service__stock_item")
    )
    sales: dict[int, list[int]] = defaultdict(list)
    for line_id, root in roots.items():
        sales[root].append(line_id)

    out = MarginPeriod()
    for lines in sales.values():
        after = [g for ln in lines for g in given1.get(ln, ())]
        if not after:
            continue  # nothing of it left the shelf yet: not a sale
        before = [g for ln in lines for g in given0.get(ln, ())]
        item_id = next(services[ln] for ln in lines if ln in given1)
        billed = [bills[ln] for ln in lines if ln in bills]
        old = [b for b in billed if b.approved_at < start]
        for sign, given, side in (
            (1, after, [(b, b.after) for b in billed]),
            (-1, before, [(b, b.before) for b in old]),
        ):
            shares = margin.settle_sale(given, [state for _, state in side])
            for (bill, _), share in zip(side, shares, strict=True):
                for row in (out.total, out.by_item[item_id], out.by_list[bill.price_list_id]):
                    row.add(share, sign)
        if not billed:
            cost = sum((margin.cost_of(g) for g in after), ZERO)
            out.cost_not_billed += cost - sum((margin.cost_of(g) for g in before), ZERO)
    return out


def _cells(row: MarginRow) -> dict[str, Cell]:
    return {
        "units": row.units,
        "sales": m(row.sales),
        "cost": m(row.cost),
        "gross_margin": m(row.sales - row.cost),
        "margin_percent": margin.margin_percent(row.sales, row.cost),
        "sales_without_cost": m(row.sales_without_cost),
    }


def _columns(first: Column) -> list[Column]:
    return [
        first,
        Column("units", "int"),
        Column("sales", "money"),
        Column("cost", "money"),
        Column("gross_margin", "money"),
        Column("margin_percent", "percent"),
        Column("sales_without_cost", "money"),
    ]


def _section(key: str, first: Column, rows: list[dict[str, Cell]], total: MarginRow) -> Section:
    """Least profitable first: the losses are what the reader came for."""
    columns = _columns(first)
    rows.sort(key=lambda r: (as_money(r["gross_margin"]), str(r[first.key])))
    foot = totals(rows, columns, first.key)
    foot["margin_percent"] = margin.margin_percent(total.sales, total.cost)
    shown, truncated = capped(rows)
    return Section(key, columns, shown, foot, truncated)


def gross_margin(filters: Filters) -> Report:
    """What drugs and supplies earned over what they cost, before the center's expenses."""
    start, end = window(filters)
    period = margin_between(start, end)
    items = Item.objects.in_bulk([i for i, row in period.by_item.items() if row])
    lists = PriceList.objects.in_bulk([i for i, row in period.by_list.items() if row])
    item_rows: list[dict[str, Cell]] = [
        {
            "item": f"{it.generic_name} {it.strength}".strip(),
            **_cells(period.by_item[pk]),
        }
        for pk, it in items.items()
    ]
    list_rows: list[dict[str, Cell]] = [
        {"price_list": name(pl), **_cells(period.by_list[pk])} for pk, pl in lists.items()
    ]
    total = period.total
    earned = m(total.sales - total.cost)
    without = m(total.sales_without_cost)
    report = Report("gross_margin", filters)
    report.metrics = [
        Metric("margin_sales", m(total.sales)),
        Metric("margin_cost", m(total.cost)),
        Metric("gross_margin", earned, tone="danger" if earned < 0 else "primary"),
        Metric("margin_percent", margin.margin_percent(total.sales, total.cost), "percent"),
        Metric("sales_without_cost", without, tone="warning" if without else "neutral"),
        Metric("cost_not_billed", m(period.cost_not_billed)),
    ]
    report.sections = [
        _section("by_price_list", Column("price_list", "name"), list_rows, total),
        _section("items", Column("item", "text"), item_rows, total),
    ]
    report.notes = [
        "margin_scope",
        "margin_not_expenses",
        "margin_when",
        "margin_without_cost",
        "margin_payer_share",
    ]
    return report
