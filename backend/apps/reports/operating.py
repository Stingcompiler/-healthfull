"""What the center earned, what it spent and what it owes suppliers (FEATURES 12.16, ADR 0036).

``operating_result`` puts together figures other reports already show, on their own bases, and
says which: sales billed as in the revenue report (approved invoices less discounts and credit
notes, payer shares included), the cost of the goods given (``costing.cost_of_goods``), the
doctors' shares of the months that end in the period, and from the ledger the expenses paid,
the payer rejections written off and the drawers' shortages. It is a guide for the owner, not a
statutory statement.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.fields import BigIntegerField
from django.db.models.functions import Cast
from django.utils import timezone

from apps.doctor_shares.models import DoctorStatement, StatementStatus
from apps.ledger.models import JournalLine
from apps.payables import queries as payables
from apps.payables.models import (
    EntryKind,
    ExpenseCategory,
    PaymentVoucher,
    SupplierEntry,
    VoucherKind,
)
from apps.payments.models import MoneyOut, MoneyOutKind
from apps.pharmacy import costing
from apps.pharmacy.models import MoveKind, StockAdjustment, StockMove
from apps.pharmacy.services import RETURNED_TO_SUPPLIER
from apps.reports import labels
from apps.reports.gross_margin import margin_between
from apps.reports.kit import (
    MAX_ROWS,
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
    person,
    sum_column,
    totals,
    window,
)
from apps.reports.queries import billed_net
from domain.money import ZERO, q
from domain.payables import AGE_BUCKETS, OperatingResult, share_percent

__all__ = ["expenses", "operating_result", "result_between", "supplier_debts"]

#: Stock corrections that are no loss: opening stock, and goods sent back to their supplier.
_NOT_LOST = ("OPENING_BALANCE", RETURNED_TO_SUPPLIER)


# --- the operating result --------------------------------------------------------------------


def _posted(filters: Filters, *codes: str) -> dict[str, Decimal]:
    """Debits less credits of these accounts on the days of the period."""
    rows = (
        JournalLine.objects.filter(
            account__code__in=codes,
            entry__entry_date__gte=filters.date_from,
            entry__entry_date__lte=filters.date_to,
        )
        .order_by()
        .values("account__code")
        .annotate(d=Sum("debit"), c=Sum("credit"))
    )
    found = {row["account__code"]: m(row["d"]) - m(row["c"]) for row in rows}
    return {code: found.get(code, ZERO) for code in codes}


def _statements(filters: Filters) -> dict[str, Decimal]:
    """By status, the shares on the doctor statements of months that end in the period."""
    rows = (
        DoctorStatement.objects.filter(
            period_end__gte=filters.date_from, period_end__lte=filters.date_to
        )
        .order_by()
        .values("status")
        .annotate(share=Sum("lines_total"))
    )
    return {row["status"]: m(row["share"]) for row in rows}


def result_between(filters: Filters) -> OperatingResult:
    """The result of the period. Two periods side by side add up to the one over both."""
    start, end = window(filters)
    posted = _posted(filters, "EXPENSE", "WRITE_OFF", "CASH_OVER_SHORT")
    return OperatingResult(
        revenue=billed_net(filters),
        cost_of_goods=q(costing.cost_of_goods(start, end)),
        doctor_shares=_statements(filters).get(StatementStatus.APPROVED, ZERO),
        expenses=posted["EXPENSE"],
        write_offs=posted["WRITE_OFF"],
        cash_short=posted["CASH_OVER_SHORT"],
    )


def _months(filters: Filters) -> Iterator[Filters]:
    """The period cut at the ends of its months."""
    start = filters.date_from
    while start <= filters.date_to:
        following = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield replace(
            filters, date_from=start, date_to=min(following - timedelta(days=1), filters.date_to)
        )
        start = following


def _goods_lost(filters: Filters) -> Decimal:
    """Cost of stock taken off the books as damaged, expired, lost or short in a count, less
    what counts found."""
    start, end = window(filters)
    corrections = StockMove.objects.filter(moved_at__gte=start, moved_at__lt=end).order_by()
    not_lost = StockAdjustment.objects.filter(reason_code__code__in=_NOT_LOST)
    lost = corrections.filter(kind=MoveKind.ADJUSTMENT).exclude(
        source_type="adjustment", source_id__in=not_lost.values(k=Cast("pk", BigIntegerField()))
    ) | corrections.filter(kind=MoveKind.COUNT_CORRECTION)
    return q(-(lost.aggregate(v=Sum(F("qty_base") * F("unit_cost")))["v"] or ZERO))


def _supplier_moves(filters: Filters) -> tuple[Decimal, Decimal]:
    """Goods bought (less sent back) and money paid to suppliers (less taken back)."""
    start, end = window(filters)
    bought = SupplierEntry.objects.filter(
        kind__in=[EntryKind.RECEIPT, EntryKind.RETURN], created_at__gte=start, created_at__lt=end
    ).aggregate(t=Sum("amount"))["t"]
    paid = MoneyOut.objects.filter(
        kind=MoneyOutKind.VOUCHER,
        source_id__in=PaymentVoucher.objects.filter(kind=VoucherKind.SUPPLIER).values("pk"),
        moved_at__gte=start,
        moved_at__lt=end,
    ).aggregate(t=Sum("amount"))["t"]
    return m(bought), m(paid)


def _line(key: str, amount: Decimal, revenue: Decimal) -> dict[str, Cell]:
    return {
        "result_line": labels.name(f"result.{key}"),
        "amount": amount,
        "revenue_percent": share_percent(amount, revenue),
    }


def _expense_rows(filters: Filters) -> list[dict[str, Cell]]:
    rows = (
        JournalLine.objects.filter(
            account__code="EXPENSE",
            entry__entry_date__gte=filters.date_from,
            entry__entry_date__lte=filters.date_to,
        )
        .order_by()
        .values("expense_category_id")
        .annotate(n=Count("pk"), d=Sum("debit"), c=Sum("credit"))
    )
    spent = {row["expense_category_id"]: (row["n"], m(row["d"]) - m(row["c"])) for row in rows}
    total = sum((amount for _, amount in spent.values()), ZERO)
    out: list[dict[str, Cell]] = [
        {
            "expense_category": name(category),
            "count": spent[category.pk][0],
            "amount": spent[category.pk][1],
            "expense_percent": share_percent(spent[category.pk][1], total),
        }
        for category in ExpenseCategory.objects.filter(pk__in=spent)
    ]
    return sorted(out, key=lambda row: as_money(row["amount"]), reverse=True)


_BY_CATEGORY = [
    Column("expense_category", "name"),
    Column("count", "int"),
    Column("amount", "money"),
    Column("expense_percent", "percent"),
]


def _category_section(rows: list[dict[str, Cell]]) -> Section:
    return Section(
        "expenses_by_category", _BY_CATEGORY, rows, totals(rows, _BY_CATEGORY, "expense_category")
    )


_BY_MONTH = [
    Column("month", "date"),
    Column("billed", "money"),
    Column("goods_cost", "money"),
    Column("doctor_shares", "money"),
    Column("expenses", "money"),
    Column("losses", "money"),
    Column("operating_result", "money"),
]


def operating_result(filters: Filters) -> Report:
    """Sales less the cost of goods, the doctors' shares, the expenses and the losses."""
    months = [(part.date_from, result_between(part)) for part in _months(filters)]
    total = sum((result for _, result in months), OperatingResult())
    start, end = window(filters)
    period = margin_between(start, end)
    unapproved = _statements(filters).get(StatementStatus.DRAFT, ZERO)
    drafts = DoctorStatement.objects.filter(
        status=StatementStatus.DRAFT,
        period_end__gte=filters.date_from,
        period_end__lte=filters.date_to,
    ).count()
    bought, paid = _supplier_moves(filters)

    report = Report("operating_result", filters)
    report.metrics = [
        Metric("result_revenue", total.revenue, tone="primary"),
        Metric("result_spent", total.cost_of_goods + total.spent),
        Metric("operating_result", total.result, tone="danger" if total.result < 0 else "success"),
        Metric("result_percent", share_percent(total.result, total.revenue), "percent"),
        Metric("doctor_drafts", drafts, "int", tone="warning" if drafts else "neutral"),
    ]
    lines = [
        ("revenue", total.revenue),
        ("cost_of_goods", -total.cost_of_goods),
        ("gross_result", total.gross_result),
        ("doctor_shares", -total.doctor_shares),
        ("expenses", -total.expenses),
        ("write_offs", -total.write_offs),
        ("cash_short", -total.cash_short),
        ("operating_result", total.result),
    ]
    monthly: list[dict[str, Cell]] = [
        {
            "month": first,
            "billed": r.revenue,
            "goods_cost": r.cost_of_goods,
            "doctor_shares": r.doctor_shares,
            "expenses": r.expenses,
            "losses": r.write_offs + r.cash_short,
            "operating_result": r.result,
        }
        for first, r in months
    ]
    left_out: list[dict[str, Cell]] = [
        {"result_line": labels.name(f"left_out.{key}"), "amount": amount}
        for key, amount in (
            ("goods_lost", _goods_lost(filters)),
            ("cost_not_billed", m(period.cost_not_billed)),
            ("sales_without_cost", m(period.total.sales_without_cost)),
            ("draft_shares", unapproved),
            ("goods_bought", bought),
            ("suppliers_paid", paid),
        )
    ]
    report.sections = [
        Section(
            "result_lines",
            [
                Column("result_line", "name"),
                Column("amount", "money"),
                Column("revenue_percent", "percent"),
            ],
            [_line(key, amount, total.revenue) for key, amount in lines],
        ),
        *(
            [Section("result_by_month", _BY_MONTH, monthly, totals(monthly, _BY_MONTH, "month"))]
            if len(monthly) > 1
            else []
        ),
        _category_section(_expense_rows(filters)),
        Section("left_out", [Column("result_line", "name"), Column("amount", "money")], left_out),
    ]
    report.notes = [
        "result_not_statutory",
        "result_revenue",
        "result_cost_of_goods",
        "result_doctor_shares",
        "result_expenses",
        "result_left_out",
    ]
    return report


# --- expenses --------------------------------------------------------------------------------

_VOUCHERS = [
    Column("date", "datetime"),
    Column("voucher_no", "code"),
    Column("expense_category", "name"),
    Column("payee", "text"),
    Column("description", "text"),
    Column("paid_from", "name"),
    Column("requested_by", "name"),
    Column("approved_by", "name"),
    Column("amount", "money"),
]


def expenses(filters: Filters) -> Report:
    """Expenses by category, and every payment (and reversal) behind them."""
    start, end = window(filters)
    moves = list(
        MoneyOut.objects.filter(
            kind=MoneyOutKind.VOUCHER,
            source_id__in=PaymentVoucher.objects.filter(kind=VoucherKind.EXPENSE).values("pk"),
            moved_at__gte=start,
            moved_at__lt=end,
        ).order_by("-moved_at", "-id")[: MAX_ROWS + 1]
    )
    found = PaymentVoucher.objects.select_related(
        "category", "requested_by", "decided_by", "reversal__approved_by"
    ).in_bulk([mv.source_id for mv in moves])
    rows: list[dict[str, Cell]] = []
    for move in moves:
        voucher = found[move.source_id]
        back = move.reversal_of_id is not None
        rows.append(
            {
                "date": move.moved_at,
                "voucher_no": voucher.number,
                "expense_category": name(voucher.category),
                "payee": voucher.payee,
                "description": voucher.reversal.reason if back else voucher.description,
                "paid_from": labels.name(f"route.{move.route}"),
                "requested_by": person(voucher.requested_by),
                "approved_by": person(voucher.reversal.approved_by if back else voucher.decided_by),
                "amount": move.amount,
            }
        )
    shown, truncated = capped(rows)
    by_category = _expense_rows(filters)
    total = sum_column(by_category, "amount")
    report = Report("expenses", filters)
    report.metrics = [Metric("expenses_total", total, tone="primary")]
    report.sections = [
        _category_section(by_category),
        Section("expense_vouchers", _VOUCHERS, shown, {"amount": total}, truncated),
    ]
    report.notes = ["expenses_scope"]
    return report


# --- supplier debts --------------------------------------------------------------------------

_DEBTS = [
    Column("supplier", "name"),
    Column("phone", "code"),
    *(Column(key, "money") for key, _ in AGE_BUCKETS),
    Column("owed", "money"),
    Column("advance", "money"),
    Column("supplier_balance", "money"),
    Column("oldest_days", "days"),
]


def supplier_debts(filters: Filters) -> Report:
    """What is owed to each supplier today, by the age of the debt."""
    today: date = timezone.localdate()
    rows: list[dict[str, Cell]] = [
        {
            "supplier": name(row["supplier"]),
            "phone": row["supplier"].phone,
            **row["aging"],
            "owed": row["owed"],
            "advance": row["advance"],
            "supplier_balance": row["balance"],
            "oldest_days": row["oldest_days"],
        }
        for row in payables.supplier_rows(today)
        if row["owed"] or row["advance"]
    ]
    old = sum_column(rows, "days_61_90") + sum_column(rows, "days_over_90")
    report = Report("supplier_debts", replace(filters, date_from=today, date_to=today))
    report.metrics = [
        Metric("suppliers_owed", sum_column(rows, "owed"), tone="primary"),
        Metric("suppliers_owed_old", old, tone="warning" if old else "neutral"),
        Metric("suppliers_advance", sum_column(rows, "advance")),
    ]
    report.sections = [Section("supplier_debts", _DEBTS, rows, totals(rows, _DEBTS, "supplier"))]
    report.notes = ["supplier_debts_scope"]
    return report
