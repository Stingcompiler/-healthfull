"""The payables screens' commands: resolve what a request names, run the services, and answer
with what the screen shows next (``queries``), so a router makes one call."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from django.db import transaction

from apps.core.models import User
from apps.doctor_shares.models import DoctorStatement
from apps.payables import queries, vouchers
from apps.payables.models import ExpenseCategory, PaymentVoucher, VoucherKind, VoucherStatus
from apps.payments import money_out
from apps.payments.approvals import ApproverLogin, resolve_approver
from apps.payments.models import Bank, MoneyRoute
from apps.pharmacy.models import Supplier
from domain.errors import DomainError

__all__ = ["Transfer", "drawer_expense", "drawer_pay", "drawer_withdraw", "pay", "request"]

#: (bank code, reference, day of the transfer)
Transfer = tuple[str, str, date | None]


def _source(route: str, transfer: Transfer | None) -> money_out.From:
    if route != MoneyRoute.BANK or transfer is None:
        return money_out.From(route)
    code, reference, day = transfer
    return money_out.From(route, Bank.objects.get(code=code), reference, day)


def _required[T](value: T | None, field: str) -> T:
    if value is None:
        raise DomainError("VOUCHER_SUBJECT_REQUIRED", "Say what the voucher pays for", field=field)
    return value


def request(
    *,
    actor: User,
    kind: str,
    amount: Decimal,
    route: str,
    description: str,
    payee: str,
    document_no: str,
    category_id: int | None,
    supplier_id: int | None,
    statement_id: int | None,
    bills: list[tuple[int, Decimal]] | None,
    allow_advance: bool,
    pay_now: bool,
    transfer: Transfer | None,
) -> dict[str, Any]:
    """Ask for a voucher; with ``pay_now`` pay it in the same step, all or nothing."""
    common: dict[str, Any] = {
        "amount": amount,
        "route": route,
        "description": description,
        "payee": payee,
        "actor": actor,
    }
    with transaction.atomic():
        voucher: PaymentVoucher
        if kind == VoucherKind.EXPENSE:
            voucher = vouchers.request_expense(
                category=ExpenseCategory.objects.get(pk=_required(category_id, "category_id")),
                document_no=document_no,
                **common,
            )
        elif kind == VoucherKind.SUPPLIER:
            voucher = vouchers.request_supplier(
                supplier=Supplier.objects.get(pk=_required(supplier_id, "supplier_id")),
                document_no=document_no,
                bills=bills,
                allow_advance=allow_advance,
                **common,
            )
        else:
            voucher = vouchers.request_doctor(
                statement=DoctorStatement.objects.get(pk=_required(statement_id, "statement_id")),
                **common,
            )
        if pay_now:
            vouchers.pay(voucher.pk, source=_source(route, transfer), actor=actor)
    return queries.voucher(voucher.pk, actor)


def pay(voucher_id: int, *, transfer: Transfer | None, actor: User) -> dict[str, Any]:
    route = PaymentVoucher.objects.values_list("route", flat=True).get(pk=voucher_id)
    vouchers.pay(voucher_id, source=_source(route, transfer), actor=actor)
    return queries.voucher(voucher_id, actor)


def drawer_expense(
    *,
    actor: User,
    category_id: int,
    amount: Decimal,
    payee: str,
    description: str,
    document_no: str,
    approver: ApproverLogin | None,
) -> dict[str, Any]:
    """A cashier's expense from the drawer. Approved at the desk, or by a cashier who may
    approve, it is paid at once; otherwise it waits for a manager."""
    second = resolve_approver(approver, actor=actor)
    with transaction.atomic():
        voucher = vouchers.request_expense(
            category=ExpenseCategory.objects.get(pk=category_id),
            amount=amount,
            route=MoneyRoute.DRAWER,
            payee=payee,
            description=description,
            document_no=document_no,
            actor=actor,
            approver=second,
        )
        if voucher.status == VoucherStatus.APPROVED:
            vouchers.pay(voucher.pk, source=money_out.From(MoneyRoute.DRAWER), actor=actor)
    return queries.drawer(actor)


def drawer_pay(voucher_id: int, *, actor: User) -> dict[str, Any]:
    vouchers.pay(voucher_id, source=money_out.From(MoneyRoute.DRAWER), actor=actor)
    return queries.drawer(actor)


def drawer_withdraw(voucher_id: int, *, note: str, actor: User) -> dict[str, Any]:
    vouchers.reject(voucher_id, note=note, actor=actor)
    return queries.drawer(actor)
