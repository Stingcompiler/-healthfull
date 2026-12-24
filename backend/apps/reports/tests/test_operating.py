"""Operating result, expenses and supplier debts (FEATURES 12.16, 6.13, 8.16, ADR 0036)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.doctor_shares.tests.scene import JAN, Center
from apps.payables import vouchers
from apps.payables.tests.scene import Books, books_agree
from apps.payments.tests import api_kit as kit
from apps.pharmacy import costing
from apps.reports import gross_margin, operating, queries
from apps.reports.kit import Filters, Report, window
from apps.reports.tests.scenario import Day
from apps.reports.tests.test_gross_margin import Shop

D = Decimal
pytestmark = pytest.mark.django_db


def _today() -> Filters:
    day = timezone.localdate()
    return Filters(day, day)


def _amounts(report: Report, section: str = "result_lines") -> dict[str, Any]:
    return {row["result_line"]["en"]: row["amount"] for row in report.section(section).rows}  # type: ignore[index]


def test_the_result_takes_its_figures_from_the_other_reports(make_user: Any) -> None:
    """Revenue as in the revenue report, cost as in the stock's own calculation."""
    c = Books()
    shop = Shop(make_user)
    shop.batch(20, "13.0000")
    shop.give(shop.authorized(2), 2)  # given on an authorization, not billed yet
    shop.give(shop.sold(6), 6)
    c.pays(c.expense("70.00"))
    filters = _today()
    report = operating.operating_result(filters)
    lines = _amounts(report)
    start, end = window(filters)
    revenue = queries.revenue(filters).metric("net_revenue")
    cost = costing.cost_of_goods(start, end)
    assert cost == D("104.00")
    assert lines["Net billed revenue"] == revenue
    assert lines["Less: cost of goods given"] == -cost
    assert lines["Less: expenses paid"] == D("-70.00")
    parts = [value for name, value in lines.items() if name.startswith(("Net", "Less"))]
    assert sum(parts) == lines["Operating result"] == report.metric("operating_result")
    billed = gross_margin.margin_between(start, end)
    assert (billed.total.cost, billed.cost_not_billed) == (D("78.00"), D("26.00"))


def test_buying_and_paying_for_goods_is_not_a_cost(db: None) -> None:
    c = Books()
    receipt = c.receive("10.00", "5.00")
    c.pays(c.owes("150.00", route="bank"))
    c.send_back(receipt, 2)
    report = operating.operating_result(_today())
    assert report.metric("operating_result") == D("0.00")
    left = _amounts(report, "left_out")
    assert left["Goods received from suppliers less returns"] == D("130.00")
    assert left["Paid to suppliers less reversals"] == D("150.00")
    # Goods sent back are no loss.
    lost = "Stock damaged, expired, lost or short in a count (at cost)"
    assert left[lost] == D("0.00")
    books_agree()


def test_a_reversed_expense_leaves_no_trace_in_the_total(db: None) -> None:
    c = Books()
    kept, wrong = c.pays(c.expense("70.00")), c.pays(c.expense("30.00", description="Oops"))
    vouchers.reverse(wrong.pk, reason="paid twice", route="safe", actor=c.manager)
    report = operating.expenses(_today())
    assert report.metric("expenses_total") == D("70.00")
    rows = report.section("expense_vouchers").rows
    assert [(r["voucher_no"], r["amount"], r["description"]) for r in rows] == [
        (wrong.number, D("-30.00"), "paid twice"),
        (wrong.number, D("30.00"), "Oops"),
        (kept.number, D("70.00"), "Rent"),
    ]
    (category,) = report.section("expenses_by_category").rows
    assert (category["amount"], category["expense_percent"]) == (D("70.00"), D("100.0"))


def test_doctor_shares_count_in_the_month_they_cover(db: None) -> None:
    c = Center()
    c.rule("40")
    c.work("1000.00", day=JAN + timedelta(days=9))
    statement = c.draft()
    jan = Filters(JAN, JAN + timedelta(days=30))
    draft = operating.operating_result(jan)
    assert (draft.metric("doctor_drafts"), draft.metric("operating_result")) == (
        1,
        draft.metric("result_revenue"),
    )
    c.approve(statement)
    lines = _amounts(operating.operating_result(jan))
    assert (lines["Net billed revenue"], lines["Less: approved doctor shares"]) == (
        D("1000.00"),
        D("-400.00"),
    )
    # The month it was approved or paid in is another matter.
    assert operating.result_between(_today()).doctor_shares == D("0.00")
    # Half a month does not hold the month's end.
    assert operating.result_between(Filters(JAN, JAN + timedelta(days=9))).doctor_shares == D(0)


def test_months_add_up_to_the_period(day: Day) -> None:
    c = Books()
    c.pays(c.expense("70.00"))
    today = timezone.localdate()
    long = Filters(today - timedelta(days=70), today)
    report = operating.operating_result(long)
    months = report.section("result_by_month")
    assert len(months.rows) >= 3
    assert months.totals is not None
    assert months.totals["operating_result"] == report.metric("operating_result")
    assert operating.result_between(long).result == report.metric("operating_result")


def test_supplier_debts_by_age(db: None) -> None:
    c = Books()
    today = timezone.localdate()
    c.receive("10.00", invoiced=today - timedelta(days=95))
    c.receive("4.00", invoiced=today - timedelta(days=61))
    other = c.new_supplier()
    c.pays(c.owes("25.00", supplier=other, allow_advance=True))
    c.new_supplier()  # nothing owed: not listed
    report = operating.supplier_debts(_today())
    rows = report.section("supplier_debts").rows
    assert [(r["days_over_90"], r["days_61_90"], r["owed"], r["advance"]) for r in rows] == [
        (D("100.00"), D("40.00"), D("140.00"), D("0.00")),
        (D("0.00"), D("0.00"), D("0.00"), D("25.00")),
    ]
    assert report.metric("suppliers_owed_old") == D("140.00")
    assert c.balance() == D("140.00")


def test_who_reads_them(make_user: Any) -> None:
    desk = kit.desk(make_user)
    for key in ("operating_result", "expenses", "supplier_debts"):
        url = f"/api/reports/{key}"
        assert desk.accountant.api.get(url).status_code == 200, key
        assert desk.manager.api.get(url).status_code == 200, key
        for other in (desk.cashier, desk.doctor):
            assert other.api.get(url).status_code == 403, key
            assert other.api.get(f"{url}/export").status_code == 403, key
    # A supervisor reads other finance reports, not what the center spends or owes.
    for key in ("operating_result", "expenses", "supplier_debts"):
        assert desk.sup.api.get(f"/api/reports/{key}").status_code == 403, key
