"""Gross margin from the cost of the batches given (FEATURES 12.15, ADR 0032)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from itertools import pairwise
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import InvoiceLine
from apps.catalog.tests import engine
from apps.core.tests import builders as b
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.payments.tests import api_kit as kit
from apps.payments.tests import fin
from apps.pharmacy import costing
from apps.pharmacy import services as ps
from apps.pharmacy.models import Batch, DispenseLine
from apps.reports.gross_margin import MarginPeriod, MarginRow, gross_margin, margin_between
from apps.reports.kit import Filters

pytestmark = pytest.mark.django_db
D = Decimal
BEGINNING = datetime(2020, 1, 1, tzinfo=timezone.get_default_timezone())


class Shop:
    """A pharmacy that sells one item from batches with their own costs."""

    def __init__(self, make_user: Any) -> None:
        self.cashier = make_user(roles=["cashier"])
        self.supervisor = make_user(roles=["cashier_supervisor"])
        self.pharmacist = make_user(roles=["pharmacist"])
        self.admin = b.user(is_superuser=True)
        self.store = b.store(f"GM{b.n()}")
        self.store.allows_dispense = True
        self.store.save()
        self.item = b.item(generic_name=f"Amoxicillin {b.n()}")

    def batch(self, qty: int, cost: str, expiry: date = date(2030, 1, 1), item: Any = None) -> Any:
        batch = Batch.objects.create(
            item=item or self.item, batch_no=f"B{b.n()}", expiry_date=expiry, unit_cost=D(cost)
        )
        b.stock_move(batch, self.store, str(qty))
        return batch

    def sold(self, qty: int, price: str = "50.00") -> ServiceLine:
        line: ServiceLine = engine.cash_paid_line(
            self.item.service, qty, self.cashier, unit_price=price
        )
        return line

    def authorized(self, qty: int) -> ServiceLine:
        engine.price_version()
        fin.set_price(self.item.service, "50.00")
        [line] = orders.create_service_lines(
            b.visit(), [{"service": self.item.service, "quantity": qty}], self.cashier
        )
        orders.authorize_perform_first([line], actor=self.admin, reason="EMERGENCY")
        return line

    def give(self, line: ServiceLine, qty: int) -> None:
        ps.dispense(
            visit=line.visit,
            store=self.store,
            actor=self.pharmacist,
            requests=[ps.DispenseRequest(service_line_id=line.pk, quantity=qty)],
        )

    def give_back(self, line: ServiceLine, qty: int) -> None:
        ps.return_dispense(
            DispenseLine.objects.filter(service_line=line).latest("pk"),
            quantity=qty,
            actor=self.pharmacist,
            reason_code="PATIENT_RETURNED",
            approver=self.supervisor,
        )

    def credit(self, line: ServiceLine, qty: int | None = None, *, rebill: bool = False) -> Any:
        il = InvoiceLine.objects.get(service_line=line)
        draft = billing.create_credit_note(
            il.invoice,
            [(il, qty or int(il.quantity))],
            actor=self.cashier,
            reason="PRICE_ERROR",
        )
        return billing.approve_credit_note(draft, actor=self.supervisor, rebill=rebill)


@pytest.fixture
def shop(make_user: Any) -> Shop:
    return Shop(make_user)


def now() -> datetime:
    return timezone.now()


def figures(row: MarginRow) -> tuple[int, str, str, str]:
    return row.units, str(row.sales), str(row.cost), str(row.sales_without_cost)


def period(start: datetime, end: datetime | None = None) -> MarginPeriod:
    return margin_between(start, end or now())


def test_sales_are_set_against_the_cost_of_the_batches_actually_given(shop: Shop) -> None:
    shop.batch(4, "10.0000", date(2029, 1, 1))  # first to expire, so given first
    shop.batch(20, "13.0000")
    line = shop.sold(6)
    t0 = now()
    assert figures(period(BEGINNING, t0).total) == (0, "0.00", "0.00", "0.00")  # paid, not given
    shop.give(line, 6)
    out = period(t0)
    assert figures(out.total) == (6, "300.00", "66.00", "0.00")  # 4 x 10 + 2 x 13
    assert figures(out.by_item[shop.item.pk]) == figures(out.total)
    assert figures(out.by_list[fin.cash_list().pk]) == figures(out.total)
    # A later purchase at another cost changes nothing that was already given.
    Batch.objects.filter(item=shop.item).update(unit_cost=D("99.0000"))
    assert figures(period(t0).total) == (6, "300.00", "66.00", "0.00")


def test_a_partial_dispense_counts_only_what_was_given(shop: Shop) -> None:
    shop.batch(20, "10.0000")
    line = shop.sold(10)
    shop.give(line, 4)
    t1 = now()
    assert figures(period(BEGINNING, t1).total) == (4, "200.00", "40.00", "0.00")
    shop.give(line, 6)
    assert figures(period(t1).total) == (6, "300.00", "60.00", "0.00")
    assert figures(period(BEGINNING).total) == (10, "500.00", "100.00", "0.00")


def test_a_return_and_its_credit_note_belong_to_their_own_period(shop: Shop) -> None:
    shop.batch(20, "10.0000")
    line = shop.sold(6)
    shop.give(line, 6)
    t1 = now()
    shop.credit(line, 2)
    shop.give_back(line, 2)
    t2 = now()
    assert figures(period(BEGINNING, t1).total) == (6, "300.00", "60.00", "0.00")  # unchanged
    assert figures(period(t1, t2).total) == (-2, "-100.00", "-20.00", "0.00")
    assert figures(period(BEGINNING, t2).total) == (4, "200.00", "40.00", "0.00")


def test_credited_but_not_returned_keeps_the_cost_as_a_loss(shop: Shop) -> None:
    shop.batch(20, "10.0000")
    line = shop.sold(6)
    shop.give(line, 6)
    shop.credit(line)
    assert figures(period(BEGINNING).total) == (0, "0.00", "60.00", "0.00")


def test_a_corrected_bill_takes_the_cost_with_it(shop: Shop) -> None:
    shop.batch(20, "10.0000")
    line = shop.sold(6)
    shop.give(line, 6)
    t1 = now()
    shop.credit(line, rebill=True)
    new = ServiceLine.objects.get(replaces=line)
    assert not DispenseLine.objects.filter(service_line=new).exists()
    fin.invoice(new.visit, shop.cashier, [new])
    t2 = now()
    # The correction at the same price earns nothing twice and loses nothing.
    assert figures(period(t1, t2).total) == (0, "0.00", "0.00", "0.00")
    assert figures(period(BEGINNING, t2).total) == (6, "300.00", "60.00", "0.00")
    # A return is recorded on the line that was dispensed; the sale still finds it.
    shop.give_back(line, 6)
    assert figures(period(t2).total) == (0, "0.00", "-60.00", "0.00")


def test_given_on_an_authorization_joins_the_margin_when_it_is_billed(shop: Shop) -> None:
    shop.batch(20, "10.0000")
    line = shop.authorized(4)
    shop.give(line, 4)
    t1 = now()
    before = period(BEGINNING, t1)
    assert figures(before.total) == (0, "0.00", "0.00", "0.00")
    assert before.cost_not_billed == D("40.00")
    fin.invoice(line.visit, shop.cashier, [line])
    after = period(t1)
    assert figures(after.total) == (4, "200.00", "40.00", "0.00")
    assert after.cost_not_billed == 0


def test_sales_without_a_recorded_cost_stay_out_of_the_margin(shop: Shop) -> None:
    shop.batch(2, "0.0000", date(2029, 1, 1))
    shop.batch(20, "10.0000")
    line = shop.sold(6)
    shop.give(line, 6)
    # Six units were sold; the money of the two without a cost is shown apart.
    assert figures(period(BEGINNING).total) == (6, "200.00", "40.00", "100.00")


def test_cost_of_goods_reconciles_with_the_margin(shop: Shop) -> None:
    """G6 reads ``cost_of_goods`` by stock date; the report's cost waits for the bill. Over all
    time they differ only by what is not billed yet."""
    shop.batch(4, "10.3333", date(2029, 1, 1))
    shop.batch(50, "13.7777")
    unbilled = shop.authorized(5)  # prices the item; the sales below lock that version
    first, second = shop.sold(6), shop.sold(9)
    shop.give(first, 6)
    t1 = now()
    shop.give(second, 7)
    shop.give(unbilled, 5)
    shop.give_back(first, 1)
    shop.credit(first, 1)
    end = now()
    whole = period(BEGINNING, end)
    goods = costing.cost_of_goods(BEGINNING, end)
    assert goods == whole.total.cost + whole.cost_not_billed
    assert goods == costing.cost_of_goods(BEGINNING, t1) + costing.cost_of_goods(t1, end)
    shop.give_back(second, 7)
    shop.give_back(unbilled, 5)
    shop.give_back(first, 1)
    later = costing.cost_of_goods(end, now())
    assert later < 0
    assert costing.cost_of_goods(BEGINNING, now()) == goods + later


def test_periods_add_up_exactly(shop: Shop) -> None:
    shop.batch(100, "3.3333")
    marks = [BEGINNING]
    lines = [shop.sold(q, "7.77") for q in (3, 7, 11)]
    for line, qty in zip(lines, (2, 7, 5), strict=True):
        shop.give(line, qty)
        marks.append(now())
    shop.credit(lines[1], 3)
    marks.append(now())
    shop.give_back(lines[1], 3)
    marks.append(now())
    parts = [margin_between(a, z).total for a, z in pairwise(marks)]
    whole = margin_between(marks[0], marks[-1]).total
    assert sum(p.sales for p in parts) == whole.sales
    assert sum(p.cost for p in parts) == whole.cost
    assert sum(p.units for p in parts) == whole.units


def test_the_report_says_what_it_leaves_out(shop: Shop) -> None:
    today = timezone.localdate()
    shop.batch(20, "60.0000")
    shop.give(shop.sold(5), 5)
    report = gross_margin(Filters(today, today))
    assert report.metric("gross_margin") == D("-50.00")
    assert report.metric("margin_percent") == D("-20.0")
    assert "margin_not_expenses" in report.notes
    [row] = report.section("items").rows
    assert (row["units"], row["sales"], row["cost"]) == (5, D("250.00"), D("300.00"))
    assert (report.section("items").totals or {})["margin_percent"] == D("-20.0")
    [by_list] = report.section("by_price_list").rows
    assert by_list["gross_margin"] == D("-50.00")


def test_an_empty_period_has_no_percentage(shop: Shop) -> None:
    day = date(2020, 1, 1)
    report = gross_margin(Filters(day, day))
    assert report.metric("margin_percent") is None
    assert report.section("items").rows == []


def test_the_query_count_does_not_grow_with_sales(shop: Shop) -> None:
    def count() -> int:
        with CaptureQueriesContext(connection) as ctx:
            margin_between(BEGINNING, now())
        return len(ctx.captured_queries)

    shop.batch(100, "10.0000")
    line = shop.sold(3)
    shop.give(line, 3)
    once = count()
    for _ in range(3):
        line = shop.sold(3)
        shop.give(line, 3)
        shop.credit(line, rebill=True)
    assert count() == once


def test_only_readers_of_both_finance_and_stock_see_it(shop: Shop, make_user: Any) -> None:
    for role, allowed in {
        "manager": True,
        "accountant": True,
        "admin": True,
        "cashier_supervisor": False,
        "pharmacist": False,
        "cashier": False,
        "doctor": False,
    }.items():
        api = kit.actor(make_user, f"gm_{role}", role).api
        for path in ("gross_margin", "gross_margin/export"):
            response = api.get(f"/api/reports/{path}")
            assert response.status_code == (200 if allowed else 403), (role, path)
        if allowed:
            notes = api.get("/api/reports/gross_margin").json()["notes"]
            assert len(notes) == 5
            assert all(n["ar"] and n["en"] for n in notes)
