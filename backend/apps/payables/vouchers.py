"""Payment vouchers: money asked for, approved, paid, and taken back (FEATURES 6.13, ADR 0036).

Who does what:

* ``payables.record`` asks for any voucher and pays approved ones from the safe or the bank;
  ``payables.pay_from_drawer`` (cashiers) asks for an expense from the drawer and pays approved
  drawer vouchers from their own open shift.
* ``payables.approve`` decides. A request by someone who may approve is approved at once, unless
  it is above the policy's limit (``voucher_second_approval_above``) or pays them their own
  doctor statement; then another person must. A supervisor may approve at the cashier's desk.
* A paid voucher never changes. ``payables.approve`` takes it back with a reason: the money
  returns, the debt or the expense is undone today, both linked to the original.

Lock order: the drawer's shift, the voucher, then the supplier or the doctor's statement.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import pghistory
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.models import User
from apps.core.services import (
    holds_permission,
    next_number,
    notify_kind,
    policy,
    require_permission,
)
from apps.doctor_shares.models import DoctorStatement, StatementStatus
from apps.ledger import services as ledger
from apps.payables import accounts
from apps.payables.models import (
    ExpenseCategory,
    PaymentVoucher,
    SupplierEntry,
    VoucherBill,
    VoucherKind,
    VoucherReversal,
    VoucherStatus,
)
from apps.payments import money_out
from apps.payments.approvals import approver_holding
from apps.payments.models import MoneyOut, MoneyOutKind, MoneyRoute
from apps.pharmacy.models import GoodsReceipt, Supplier
from domain import ledger as dl
from domain import payables as dp
from domain.errors import DomainError
from domain.money import ZERO, require_positive

__all__ = [
    "approve",
    "pay",
    "reject",
    "request_doctor",
    "request_expense",
    "request_on_delivery",
    "request_supplier",
    "reverse",
    "statement_taken",
]


def _create(
    *,
    kind: VoucherKind,
    amount: Decimal,
    route: str,
    payee: str,
    description: str,
    document_no: str,
    actor: User,
    approver: User | None = None,
    bills: Sequence[tuple[int, Decimal]] = (),
    category: ExpenseCategory | None = None,
    supplier: Supplier | None = None,
    statement: DoctorStatement | None = None,
) -> PaymentVoucher:
    if not payee.strip():
        raise DomainError("PAYEE_REQUIRED", "Say who receives the money")
    if not description.strip():
        raise DomainError("DESCRIPTION_REQUIRED", "Say what the money is for")
    voucher = PaymentVoucher.objects.create(
        number=next_number("PV"),
        kind=kind,
        amount=require_positive(amount, "amount"),
        route=route,
        payee=payee.strip()[:200],
        description=description.strip()[:500],
        document_no=document_no.strip()[:60],
        category=category,
        supplier=supplier,
        statement=statement,
        requested_by=actor,
    )
    for debt_id, part in bills:
        VoucherBill.objects.create(voucher=voucher, debt_id=debt_id, amount=part)
    if approver is not None:
        _approve(voucher, approver_holding(approver, "payables.approve"))
    elif _may_approve_own(voucher, actor):
        _approve(voucher, actor)
    else:
        notify_kind("voucher_waiting", voucher_id=voucher.pk, voucher_number=voucher.number)
    return voucher


def _pays_own_doctor(voucher: PaymentVoucher, user: User) -> bool:
    return voucher.statement is not None and voucher.statement.doctor.user_id == user.pk


def _may_approve_own(voucher: PaymentVoucher, actor: User) -> bool:
    return (
        holds_permission(actor, "payables.approve")
        and not dp.needs_second_person(voucher.amount, policy().voucher_second_approval_above)
        and not _pays_own_doctor(voucher, actor)
    )


def request_expense(
    *,
    category: ExpenseCategory,
    amount: Decimal,
    route: str,
    payee: str,
    description: str,
    actor: User,
    document_no: str = "",
    approver: User | None = None,
) -> PaymentVoucher:
    """Ask for money for an expense. ``approver`` approved at the desk with their own login.

    Raises:
        PermissionRequired: without ``payables.record`` (a cashier with
            ``payables.pay_from_drawer`` may ask for drawer money only).
        DomainError: ``CATEGORY_INACTIVE``, ``PAYEE_REQUIRED``, ``DESCRIPTION_REQUIRED``,
            ``INVALID_AMOUNT``, ``VOUCHER_SECOND_APPROVER``, ``APPROVER_NOT_PERMITTED``.
    """
    if not (route == MoneyRoute.DRAWER and holds_permission(actor, "payables.pay_from_drawer")):
        require_permission(actor, "payables.record")
    if not category.active:
        raise DomainError("CATEGORY_INACTIVE", "This expense category is not in use")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="request expense"):
        return _create(
            kind=VoucherKind.EXPENSE,
            category=category,
            amount=amount,
            route=route,
            payee=payee,
            description=description,
            document_no=document_no,
            actor=actor,
            approver=approver,
        )


def request_supplier(
    *,
    supplier: Supplier,
    amount: Decimal,
    route: str,
    actor: User,
    description: str = "",
    payee: str = "",
    document_no: str = "",
    bills: Sequence[tuple[int, Decimal]] | None = None,
    allow_advance: bool = False,
) -> PaymentVoucher:
    """Ask for money for a supplier: for the debts in ``bills`` (entry id, amount), or the
    oldest first; the rest is an advance when ``allow_advance`` says so.

    Raises:
        PermissionRequired: without ``payables.record``.
        DomainError: ``SUPPLIER_ACCOUNTS_NOT_STARTED``, ``SUPPLIER_DEBT_OVERPAID`` (counting
            what waiting vouchers already ask for), ``VOUCHER_BILLS_DUPLICATE``,
            ``SUPPLIER_ADVANCE_CONFIRM``, and those of :func:`request_expense`.
    """
    require_permission(actor, "payables.record")
    if accounts.started() is None:
        raise DomainError(
            "SUPPLIER_ACCOUNTS_NOT_STARTED", "A manager has to start the supplier accounts first"
        )
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="request supplier payment"):
        locked = accounts.lock_supplier(supplier.pk)
        plan = dp.plan_payment(
            amount,
            accounts.open_debts(locked, unpromised=True),
            bills,
            allow_advance=allow_advance,
        )
        return _create(
            kind=VoucherKind.SUPPLIER,
            supplier=locked,
            bills=plan.settles,
            amount=amount,
            route=route,
            payee=payee.strip() or locked.name_ar or locked.name_en,
            description=description.strip() or _paid_receipts(plan) or locked.code,
            document_no=document_no,
            actor=actor,
        )


def _paid_receipts(plan: dp.Plan) -> str:
    """The receipts a supplier payment settles, for a voucher nobody described."""
    numbers = (
        SupplierEntry.objects.filter(
            pk__in=[debt_id for debt_id, _ in plan.settles], receipt__isnull=False
        )
        .order_by("id")
        .values_list("receipt__number", flat=True)
    )
    return ", ".join(numbers)


def request_on_delivery(
    receipt: GoodsReceipt, entry: SupplierEntry | None, *, actor: User
) -> PaymentVoucher | None:
    """The supplier takes cash on delivery: a drawer voucher for what the receipt just posted
    still owes. Whoever may post the receipt may ask for it; it is approved like any other and
    a cashier pays it. None when an advance already covers the receipt.

    Raises:
        DomainError: ``SUPPLIER_ACCOUNTS_NOT_STARTED``.
    """
    if entry is None:
        raise DomainError(
            "SUPPLIER_ACCOUNTS_NOT_STARTED", "A manager has to start the supplier accounts first"
        )
    left = accounts.with_open(SupplierEntry.objects.filter(pk=entry.pk)).get().open_amount
    if left <= 0:
        return None
    return _create(
        kind=VoucherKind.SUPPLIER,
        supplier=receipt.supplier,
        bills=[(entry.pk, left)],
        amount=left,
        route=MoneyRoute.DRAWER,
        payee=receipt.supplier.name_ar or receipt.supplier.name_en,
        description=f"{receipt.number} {receipt.supplier_invoice_no}".strip(),
        document_no=receipt.supplier_invoice_no,
        actor=actor,
    )


def statement_taken(statement: DoctorStatement) -> Decimal:
    """What standing vouchers have paid, or wait to pay, of a doctor's statement."""
    total = (
        PaymentVoucher.objects.filter(statement=statement, reversed=False)
        .exclude(status=VoucherStatus.REJECTED)
        .aggregate(total=Sum("amount"))["total"]
    )
    return total or ZERO


def request_doctor(
    *,
    statement: DoctorStatement,
    amount: Decimal,
    route: str,
    actor: User,
    description: str = "",
    payee: str = "",
) -> PaymentVoucher:
    """Ask for the payment of a doctor's approved statement, whole or in part.

    Raises:
        PermissionRequired: without ``payables.record``.
        DomainError: ``DOCTOR_STATEMENT_NOT_APPROVED``, ``DOCTOR_STATEMENT_OVERPAID``.
    """
    require_permission(actor, "payables.record")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="request doctor payment"):
        locked = (
            DoctorStatement.objects.select_for_update(no_key=True, of=("self",))
            .select_related("doctor__user")
            .get(pk=statement.pk)
        )
        if locked.status != StatementStatus.APPROVED:
            raise DomainError("DOCTOR_STATEMENT_NOT_APPROVED", "Only an approved statement is paid")
        dp.require_within_due(amount, due=locked.amount_due, taken=statement_taken(locked))
        return _create(
            kind=VoucherKind.DOCTOR,
            statement=locked,
            amount=amount,
            route=route,
            payee=payee.strip() or locked.doctor.user.display_name_ar,
            description=description.strip() or str(locked.number),
            document_no=str(locked.number),
            actor=actor,
        )


# --- decisions -----------------------------------------------------------------------------


def _lock(voucher_id: int) -> PaymentVoucher:
    return (
        PaymentVoucher.objects.select_for_update(of=("self",))
        .select_related("supplier", "statement__doctor__user", "category")
        .get(pk=voucher_id)
    )


def _approve(voucher: PaymentVoucher, approver: User) -> None:
    dp.require_transition(dp.VoucherStatus(voucher.status), dp.VoucherStatus.APPROVED)
    dp.require_approver(
        requester_id=voucher.requested_by_id,
        approver_id=approver.pk,
        amount=voucher.amount,
        limit=policy().voucher_second_approval_above,
    )
    if _pays_own_doctor(voucher, approver):
        raise DomainError("VOUCHER_OWN_PAYOUT", "Nobody approves a payment to themselves")
    voucher.status = VoucherStatus.APPROVED
    voucher.decided_by = approver
    voucher.decided_at = timezone.now()
    voucher.save(update_fields=["status", "decided_by", "decided_at"])


def approve(voucher_id: int, *, actor: User) -> PaymentVoucher:
    """Approve a waiting voucher.

    Raises:
        PermissionRequired: without ``payables.approve``.
        DomainError: ``VOUCHER_NOT_REQUESTED``, ``VOUCHER_SECOND_APPROVER``,
            ``VOUCHER_OWN_PAYOUT``.
    """
    require_permission(actor, "payables.approve")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="approve voucher"):
        voucher = _lock(voucher_id)
        _approve(voucher, actor)
    return voucher


def reject(voucher_id: int, *, note: str, actor: User) -> PaymentVoucher:
    """Refuse a voucher that is not paid yet, with a reason. Whoever asked for it may take
    their own request back.

    Raises:
        PermissionRequired: without ``payables.approve``, on someone else's voucher.
        DomainError: ``REASON_REQUIRED``, ``VOUCHER_NOT_REQUESTED``.
    """
    if not note.strip():
        raise DomainError("REASON_REQUIRED", "Say why the voucher is refused")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="reject voucher"):
        voucher = _lock(voucher_id)
        if voucher.requested_by_id != actor.pk:
            require_permission(actor, "payables.approve")
        dp.require_transition(dp.VoucherStatus(voucher.status), dp.VoucherStatus.REJECTED)
        voucher.status = VoucherStatus.REJECTED
        voucher.decided_by = actor
        voucher.decided_at = timezone.now()
        voucher.decision_note = note.strip()[:500]
        voucher.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
    return voucher


# --- money ---------------------------------------------------------------------------------


def _post(voucher: PaymentVoucher, money: MoneyOut, actor: User) -> None:
    ledger.post(
        dl.post_voucher(
            voucher.pk,
            voucher.amount,
            route=dl.MoneyRoute(money.route),
            shift_id=money.shift_id,
            category_id=voucher.category_id,
            supplier_id=voucher.supplier_id,
            doctor_id=None if voucher.statement is None else voucher.statement.doctor_id,
            reversal=money.reversal_of_id is not None,
        ),
        actor=actor,
        shift_id=money.shift_id,
    )


def pay(voucher_id: int, *, source: money_out.From, actor: User) -> PaymentVoucher:
    """Pay an approved voucher from the place it was approved for.

    Raises:
        PermissionRequired: a drawer voucher without ``payables.pay_from_drawer``, any other
            without ``payables.record``.
        DomainError: ``VOUCHER_NOT_APPROVED``, ``VOUCHER_ROUTE_DIFFERS``,
            ``SUPPLIER_DEBT_OVERPAID`` (the debt shrank since), and the errors of
            ``apps.payments.money_out.pay``.
    """
    route = PaymentVoucher.objects.values_list("route", flat=True).get(pk=voucher_id)
    drawer = route == MoneyRoute.DRAWER
    require_permission(actor, "payables.pay_from_drawer" if drawer else "payables.record")
    if source.route != route:
        raise DomainError(
            "VOUCHER_ROUTE_DIFFERS", "The voucher was approved to be paid from elsewhere"
        )
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="pay voucher"):
        shift = money_out.lock_drawer(route, actor)
        voucher = _lock(voucher_id)
        dp.require_transition(dp.VoucherStatus(voucher.status), dp.VoucherStatus.PAID)
        supplier = (
            None if voucher.supplier_id is None else accounts.lock_supplier(voucher.supplier_id)
        )
        money = money_out.pay(
            kind=MoneyOutKind.VOUCHER,
            source_id=voucher.pk,
            document=voucher.number,
            payee=voucher.payee,
            amount=voucher.amount,
            source=source,
            actor=actor,
            shift=shift,
        )
        voucher.status = VoucherStatus.PAID
        voucher.money = money
        voucher.save(update_fields=["status", "money"])
        if supplier is not None:
            bills = list(voucher.bills.order_by("id").values_list("debt_id", "amount"))
            accounts.add_payment(voucher, supplier, bills, actor=actor)
        _post(voucher, money, actor)
    return voucher


def reverse(voucher_id: int, *, reason: str, route: str, actor: User) -> PaymentVoucher:
    """Take back a paid voucher recorded or paid by mistake: its money returns by ``route``
    (cash to the safe or a drawer, a transfer to its bank), its expense is undone today or its
    debts are owed again. The voucher itself stays as it was, marked and linked.

    Raises:
        PermissionRequired: without ``payables.approve``.
        DomainError: ``REASON_REQUIRED``, ``VOUCHER_NOT_PAID``, ``VOUCHER_REVERSED``,
            ``VOUCHER_OWN_PAYOUT``, ``PAYOUT_RETURN_ROUTE``, ``SHIFT_NOT_OPEN``.
    """
    require_permission(actor, "payables.approve")
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "Say why the payment is taken back")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="reverse voucher"):
        paid_from = (
            PaymentVoucher.objects.filter(pk=voucher_id)
            .values_list("money__shift_id", flat=True)
            .get()
        )
        shift = money_out.lock_return(route, paid_from, actor)
        voucher = _lock(voucher_id)
        dp.require_reversible(dp.VoucherStatus(voucher.status), reversed_=voucher.reversed)
        if _pays_own_doctor(voucher, actor):
            raise DomainError("VOUCHER_OWN_PAYOUT", "Nobody decides on a payment to themselves")
        paid = MoneyOut.objects.get(voucher=voucher)
        money = money_out.take_back(paid, route=route, actor=actor, shift=shift)
        VoucherReversal.objects.create(
            voucher=voucher, reason=reason.strip()[:500], approved_by=actor, money=money
        )
        if voucher.supplier_id is not None:
            accounts.lock_supplier(voucher.supplier_id)
            accounts.undo(SupplierEntry.objects.get(voucher=voucher), reason=reason, actor=actor)
        _post(voucher, money, actor)
        voucher.refresh_from_db()
    return voucher
