"""Read side of the payables screens (FEATURES 6.13, 8.16): plain JSON for ``/api/payables`` and
the rows of its reports. Open amounts come from ``accounts``, ages from ``domain.payables``."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import Exists, F, OuterRef, Q, QuerySet, Sum, Window
from django.utils import timezone

from api.pagination import paginate
from apps.core.models import User
from apps.core.services import holds_permission, policy
from apps.doctor_shares.models import DoctorStatement, StatementStatus
from apps.payables import accounts
from apps.payables.models import (
    EntryKind,
    ExpenseCategory,
    PaymentVoucher,
    SupplierEntry,
    VoucherStatus,
)
from apps.payments import services as payments
from apps.payments.models import Bank, MoneyOut, MoneyRoute, Shift, ShiftStatus
from apps.pharmacy.models import Supplier
from domain import payables as dp
from domain.money import ZERO

__all__ = [
    "categories",
    "drawer",
    "entries",
    "options",
    "statement_payments",
    "supplier",
    "supplier_rows",
    "suppliers",
    "voucher",
    "vouchers",
]

_MINE = 50


def _m(value: Decimal | None) -> str:
    return f"{value or ZERO:.2f}"


def _name(obj: Any) -> dict[str, Any]:
    return {"id": obj.pk, "code": obj.code, "name_ar": obj.name_ar, "name_en": obj.name_en}


def _user(user: User) -> dict[str, Any]:
    return {
        "id": user.pk,
        "username": user.username,
        "full_name_ar": user.full_name_ar,
        "full_name_en": user.full_name_en,
    }


def _category(category: ExpenseCategory) -> dict[str, Any]:
    return {**_name(category), "active": category.active}


def categories(*, active_only: bool = False) -> list[dict[str, Any]]:
    rows = ExpenseCategory.objects.order_by("id")
    return [_category(c) for c in (rows.filter(active=True) if active_only else rows)]


def _limit() -> str | None:
    limit = policy().voucher_second_approval_above
    return None if limit is None else _m(limit)


def options() -> dict[str, Any]:
    start = accounts.started()
    return {
        "today": timezone.localdate(),
        "accounts_started_at": None if start is None else start.started_at,
        "second_approval_above": _limit(),
        "categories": categories(active_only=True),
        "banks": [_name(bank) for bank in Bank.objects.filter(active=True)],
    }


# --- supplier accounts -----------------------------------------------------------------------


def _aging(buckets: Mapping[str, Decimal]) -> dict[str, str]:
    return {key: _m(value) for key, value in buckets.items()}


def supplier_rows(today: date) -> list[dict[str, Any]]:
    """Every supplier with an account, the largest debt first: amounts as ``Decimal``."""
    by_supplier: dict[int, list[Any]] = defaultdict(list)
    for entry in accounts.with_open(SupplierEntry.objects.all()):
        by_supplier[entry.supplier_id].append(entry)
    rows = []
    for found in Supplier.objects.filter(pk__in=by_supplier).order_by("code"):
        items = by_supplier[found.pk]
        debts = [dp.OpenItem(e.pk, e.dated, e.open_amount) for e in items if e.amount > 0]
        aged = dp.aging(debts, today)
        advance = sum((e.open_amount for e in items if e.amount < 0), ZERO)
        rows.append(
            {
                "supplier": found,
                "owed": aged.total,
                "advance": advance,
                "balance": aged.total - advance,
                "promised": sum((e.promised for e in items), ZERO),
                "oldest_days": aged.oldest_days,
                "aging": aged.buckets,
            }
        )
    return sorted(rows, key=lambda r: (-r["owed"], r["supplier"].code))


def _supplier_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "supplier": _name(row["supplier"]),
        "phone": row["supplier"].phone,
        "owed": _m(row["owed"]),
        "advance": _m(row["advance"]),
        "balance": _m(row["balance"]),
        "promised": _m(row["promised"]),
        "oldest_days": row["oldest_days"],
        "aging": _aging(row["aging"]),
    }


def suppliers() -> dict[str, Any]:
    """What the center owes: every active supplier, and any other with an account."""
    today = timezone.localdate()
    start = accounts.started()
    rows = supplier_rows(today)
    totals = {key: sum((r["aging"][key] for r in rows), ZERO) for key, _ in dp.AGE_BUCKETS}
    seen = {r["supplier"].pk for r in rows}
    idle = Supplier.objects.filter(active=True).exclude(pk__in=seen).order_by("code")
    empty = dp.aging([], today).buckets
    rows += [
        {
            "supplier": s,
            "owed": ZERO,
            "advance": ZERO,
            "balance": ZERO,
            "promised": ZERO,
            "oldest_days": None,
            "aging": empty,
        }
        for s in idle
    ]
    return {
        "started_at": None if start is None else start.started_at,
        "today": today,
        "owed": _m(sum((r["owed"] for r in rows), ZERO)),
        "advance": _m(sum((r["advance"] for r in rows), ZERO)),
        "aging": _aging(totals),
        "suppliers": [_supplier_row(r) for r in rows],
    }


def _document(entry: SupplierEntry) -> str:
    """The number a person looks for: the receipt, return or voucher behind the entry."""
    if entry.reversal_of is not None:
        return _document(entry.reversal_of)
    if entry.voucher is not None:
        return entry.voucher.number
    if entry.adjustment is not None:
        return entry.adjustment.number
    return "" if entry.receipt is None else entry.receipt.number


def _invoice_no(entry: SupplierEntry) -> str:
    return "" if entry.receipt is None else entry.receipt.supplier_invoice_no


_ENTRY_RELATED = ("receipt", "adjustment", "voucher", "reversal_of__voucher", "created_by")


def _open_item(entry: Any, today: date) -> dict[str, Any]:
    return {
        "id": entry.pk,
        "kind": entry.kind,
        "document": _document(entry),
        "supplier_invoice_no": _invoice_no(entry),
        "dated": entry.dated,
        "days": max((today - entry.dated).days, 0),
        "amount": _m(entry.amount),
        "open": _m(entry.open_amount),
        "promised": _m(entry.promised),
    }


def supplier(supplier_id: int) -> dict[str, Any]:
    found = Supplier.objects.get(pk=supplier_id)
    today = timezone.localdate()
    start = accounts.started()
    items = [
        e
        for e in accounts.with_open(
            SupplierEntry.objects.filter(supplier=found)
            .select_related(*_ENTRY_RELATED)
            .order_by("dated", "id")
        )
        if e.open_amount > 0
    ]
    debts = [e for e in items if e.amount > 0]
    advances = [e for e in items if e.amount < 0]
    aged = dp.aging([dp.OpenItem(e.pk, e.dated, e.open_amount) for e in debts], today)
    advance = sum((e.open_amount for e in advances), ZERO)
    return {
        **_supplier_row(
            {
                "supplier": found,
                "owed": aged.total,
                "advance": advance,
                "balance": aged.total - advance,
                "promised": sum((e.promised for e in debts), ZERO),
                "oldest_days": aged.oldest_days,
                "aging": aged.buckets,
            }
        ),
        "started_at": None if start is None else start.started_at,
        "today": today,
        "debts": [_open_item(e, today) for e in debts],
        "advances": [_open_item(e, today) for e in advances],
    }


def _entry(entry: Any) -> dict[str, Any]:
    return {
        "id": entry.pk,
        "kind": entry.kind,
        "recorded_at": entry.created_at,
        "recorded_by": _user(entry.created_by),
        "dated": entry.dated,
        "document": _document(entry),
        "receipt_id": entry.receipt_id,
        "voucher_id": entry.voucher_id or getattr(entry.reversal_of, "voucher_id", None),
        "supplier_invoice_no": _invoice_no(entry),
        "note": entry.note,
        "amount": _m(entry.amount),
        "balance": _m(entry.balance),
        "reversed": entry.undone,
        "reversible": entry.kind == EntryKind.OPENING and not entry.undone,
    }


def entries(supplier_id: int, *, page: int, page_size: int) -> dict[str, Any]:
    """A supplier's account as it was written, newest first, each line with the balance after
    it."""
    rows = (
        SupplierEntry.objects.filter(supplier_id=supplier_id)
        .select_related(*_ENTRY_RELATED)
        .annotate(
            balance=Window(Sum("amount"), order_by=F("id").asc()),
            undone=Exists(SupplierEntry.objects.filter(reversal_of=OuterRef("pk"))),
        )
        .order_by("-id")
    )
    result = paginate(rows, page, page_size)
    result["items"] = [_entry(e) for e in result["items"]]
    return result


# --- vouchers --------------------------------------------------------------------------------


def _vouchers() -> QuerySet[PaymentVoucher]:
    return PaymentVoucher.objects.select_related(
        "category",
        "supplier",
        "statement__doctor__user",
        "requested_by",
        "decided_by",
        "money__moved_by",
        "money__shift",
        "money__bank",
        "reversal__approved_by",
        "reversal__money__shift",
    )


def _paid(money: MoneyOut) -> dict[str, Any]:
    return {
        "route": money.route,
        "at": money.moved_at,
        "by": _user(money.moved_by),
        "shift_number": None if money.shift is None else money.shift.number,
        "bank": None if money.bank is None else _name(money.bank),
        "reference": money.reference,
        "transfer_date": money.transfer_date,
    }


def _reversal(voucher: PaymentVoucher) -> dict[str, Any] | None:
    if not voucher.reversed:
        return None
    done = voucher.reversal
    return {
        "reason": done.reason,
        "at": done.approved_at,
        "by": _user(done.approved_by),
        "route": done.money.route,
        "shift_number": None if done.money.shift is None else done.money.shift.number,
    }


def _voucher(v: PaymentVoucher) -> dict[str, Any]:
    return {
        "id": v.pk,
        "number": v.number,
        "kind": v.kind,
        "status": v.status,
        "reversed": v.reversed,
        "amount": _m(v.amount),
        "route": v.route,
        "payee": v.payee,
        "description": v.description,
        "document_no": v.document_no,
        "category": None if v.category is None else _name(v.category),
        "supplier": None if v.supplier is None else _name(v.supplier),
        "statement": None
        if v.statement is None
        else {
            "id": v.statement.pk,
            "number": v.statement.number or "",
            "period_start": v.statement.period_start,
        },
        "requested_by": _user(v.requested_by),
        "requested_at": v.requested_at,
        "decided_by": None if v.decided_by is None else _user(v.decided_by),
        "decided_at": v.decided_at,
        "decision_note": v.decision_note,
        "same_person": v.status in (VoucherStatus.APPROVED, VoucherStatus.PAID)
        and v.decided_by_id == v.requested_by_id,
        "paid": None if v.money is None else _paid(v.money),
        "reversal": _reversal(v),
    }


def voucher(voucher_id: int, viewer: User) -> dict[str, Any]:
    v = _vouchers().get(pk=voucher_id)
    bills = list(
        v.bills.select_related(*(f"debt__{name}" for name in _ENTRY_RELATED)).order_by("id")
    )
    above = dp.needs_second_person(v.amount, policy().voucher_second_approval_above)
    own = v.statement is not None and v.statement.doctor.user_id == viewer.pk
    routes = [MoneyRoute.BANK] if v.route == MoneyRoute.BANK else [MoneyRoute.SAFE]
    if v.money is not None and v.route != MoneyRoute.BANK and _drawer_for(v.money, viewer):
        routes.insert(0, MoneyRoute.DRAWER)
    return {
        **_voucher(v),
        "bills": [
            {
                "debt_id": bill.debt_id,
                "kind": bill.debt.kind,
                "document": _document(bill.debt),
                "supplier_invoice_no": _invoice_no(bill.debt),
                "dated": bill.debt.dated,
                "amount": _m(bill.amount),
            }
            for bill in bills
        ],
        "advance": _m(
            ZERO if v.supplier is None else v.amount - sum((x.amount for x in bills), ZERO)
        ),
        "can_approve": v.status == VoucherStatus.REQUESTED
        and holds_permission(viewer, "payables.approve")
        and not own
        and not (above and v.requested_by_id == viewer.pk),
        "needs_second_person": above,
        "return_routes": routes,
    }


def _drawer_for(money: MoneyOut, viewer: User) -> bool:
    """Whether an open drawer can take the money back: the one it left, or the reader's own."""
    return Shift.objects.filter(
        Q(pk=money.shift_id) | Q(cashier=viewer), status=ShiftStatus.OPEN
    ).exists()


def vouchers(
    *,
    page: int,
    page_size: int,
    status: str | None = None,
    kind: str | None = None,
    supplier_id: int | None = None,
    category_id: int | None = None,
    statement_id: int | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """Newest first; those waiting for a decision or for payment can be asked for alone."""
    rows = _vouchers()
    exact = {
        "status": status,
        "kind": kind,
        "supplier_id": supplier_id,
        "category_id": category_id,
        "statement_id": statement_id,
    }
    rows = rows.filter(**{name: value for name, value in exact.items() if value is not None})
    if q and q.strip():
        term = q.strip()
        rows = rows.filter(
            Q(number__icontains=term)
            | Q(payee__icontains=term)
            | Q(description__icontains=term)
            | Q(document_no__icontains=term)
            | Q(money__reference__icontains=term)
        )
    result = paginate(rows.order_by("-requested_at", "-id"), page, page_size)
    result["items"] = [_voucher(v) for v in result["items"]]
    return result


# --- the drawer ------------------------------------------------------------------------------


def drawer(viewer: User) -> dict[str, Any]:
    """What a cashier sees of all this: approved vouchers waiting for a drawer, and the drawer
    vouchers they asked for or paid themselves."""
    rows = _vouchers().filter(route=MoneyRoute.DRAWER)
    shift = Shift.objects.filter(cashier=viewer, status=ShiftStatus.OPEN).first()
    mine: Iterable[PaymentVoucher] = rows.filter(
        Q(requested_by=viewer) | Q(money__moved_by=viewer)
    ).order_by("-requested_at", "-id")[:_MINE]
    return {
        "shift_number": None if shift is None else shift.number,
        "expected_cash": None if shift is None else _m(payments.expected_cash(shift)),
        "second_approval_above": _limit(),
        "categories": categories(active_only=True),
        "to_pay": [
            _voucher(v) for v in rows.filter(status=VoucherStatus.APPROVED).order_by("decided_at")
        ],
        "mine": [_voucher(v) for v in mine],
    }


# --- doctors ---------------------------------------------------------------------------------


def statement_payments(
    *, page: int, page_size: int, open_only: bool = False, statement_id: int | None = None
) -> dict[str, Any]:
    """Approved statements that owe their doctor something, with what was paid of each."""
    standing = Q(vouchers__reversed=False)
    paid = Sum("vouchers__amount", filter=standing & Q(vouchers__status=VoucherStatus.PAID))
    waiting = Sum(
        "vouchers__amount",
        filter=Q(vouchers__status__in=[VoucherStatus.REQUESTED, VoucherStatus.APPROVED]),
    )
    rows = (
        DoctorStatement.objects.filter(status=StatementStatus.APPROVED, net__gt=0)
        .select_related("doctor__user")
        .annotate(paid=paid, waiting=waiting)
        .order_by("-period_start", "doctor_id")
    )
    if statement_id is not None:
        rows = rows.filter(pk=statement_id)
    if open_only:
        rows = rows.filter(Q(paid__isnull=True) | Q(paid__lt=F("net")))
    result = paginate(rows, page, page_size)
    result["items"] = [
        {
            "id": s.pk,
            "number": s.number or "",
            "doctor_name_ar": s.doctor.user.display_name_ar,
            "doctor_name_en": s.doctor.user.display_name_en,
            "period_start": s.period_start,
            "approved_at": s.approved_at,
            "amount_due": _m(s.amount_due),
            "paid": _m(s.paid),
            "waiting": _m(s.waiting),
            "remaining": _m(s.amount_due - (s.paid or ZERO) - (s.waiting or ZERO)),
        }
        for s in result["items"]
    ]
    return result
