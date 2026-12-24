"""Supplier accounts: what the center owes each supplier (FEATURES 8.16, ADR 0036).

Every change of an account is one ``SupplierEntry`` with its ledger entry, written here; the
debts it settles are ``SupplierMatch`` rows. The supplier row is locked first (``FOR NO KEY
UPDATE``), so two people working on one supplier follow each other; the database checks again
that no debt is settled twice.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pghistory
from django.db import connection, transaction
from django.db.models import Case, DecimalField, F, OuterRef, QuerySet, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.models import User
from apps.core.services import require_permission
from apps.ledger import services as ledger
from apps.payables.models import (
    EntryKind,
    PaymentVoucher,
    SupplierAccountsStart,
    SupplierEntry,
    SupplierMatch,
    VoucherBill,
    VoucherStatus,
)
from apps.pharmacy.models import GoodsReceipt, StockAdjustment, Supplier
from domain import ledger as dl
from domain import payables as dp
from domain.errors import DomainError
from domain.money import ZERO, require_money

__all__ = [
    "add_opening",
    "add_payment",
    "goods_returned",
    "lock_supplier",
    "open_credits",
    "open_debts",
    "receipt_posted",
    "reverse_opening",
    "start_accounts",
    "started",
    "undo",
    "use_advance",
    "with_open",
]

_MONEY: DecimalField[Decimal, Decimal] = DecimalField(max_digits=14, decimal_places=2)


# --- the start -----------------------------------------------------------------------------


def _start_lock(*, shared: bool) -> None:
    """Receipts being posted and the start of the accounts wait for each other, so no receipt
    slips between them without its debt."""
    kind = "_shared" if shared else ""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT pg_advisory_xact_lock{kind}(hashtext('payables.start'))")


def started() -> SupplierAccountsStart | None:
    return SupplierAccountsStart.objects.first()


def _require_started() -> SupplierAccountsStart:
    start = started()
    if start is None:
        raise DomainError(
            "SUPPLIER_ACCOUNTS_NOT_STARTED", "A manager has to start the supplier accounts first"
        )
    return start


def start_accounts(*, actor: User) -> SupplierAccountsStart:
    """From now on every goods receipt owes its supplier. Earlier ones never do by themselves.

    Raises:
        PermissionRequired: without ``payables.manage``.
        DomainError: ``SUPPLIER_ACCOUNTS_STARTED``.
    """
    require_permission(actor, "payables.manage")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="start supplier accounts"):
        _start_lock(shared=False)
        if started() is not None:
            raise DomainError("SUPPLIER_ACCOUNTS_STARTED", "Supplier accounts already started")
        return SupplierAccountsStart.objects.create(started_at=timezone.now(), started_by=actor)


# --- open amounts --------------------------------------------------------------------------


def _matched(field: str) -> Coalesce:
    return Coalesce(
        Subquery(
            SupplierMatch.objects.filter(**{field: OuterRef("pk")})
            .order_by()
            .values(field)
            .annotate(total=Sum("amount"))
            .values("total")
        ),
        Value(ZERO),
        output_field=_MONEY,
    )


def with_open(entries: QuerySet[SupplierEntry]) -> QuerySet[Any]:
    """Entries with ``open_amount`` (what is left of the debt or, as a positive sum, of the
    credit) and ``promised`` (what waiting vouchers will pay of a debt)."""
    promised = Coalesce(
        Subquery(
            VoucherBill.objects.filter(
                debt=OuterRef("pk"),
                voucher__status__in=[VoucherStatus.REQUESTED, VoucherStatus.APPROVED],
            )
            .order_by()
            .values("debt")
            .annotate(total=Sum("amount"))
            .values("total")
        ),
        Value(ZERO),
        output_field=_MONEY,
    )
    return entries.annotate(
        _settled=_matched("debt"), _used=_matched("credit"), promised=promised
    ).annotate(
        open_amount=Case(
            When(amount__gt=0, then=F("amount") - F("_settled")),
            default=F("amount") * Value(-1) - F("_used"),
            output_field=_MONEY,
        )
    )


def _items(entries: Iterable[Any]) -> list[dp.OpenItem]:
    return [dp.OpenItem(e.pk, e.dated, e.open_amount) for e in entries]


def open_debts(supplier: Supplier, *, unpromised: bool = False) -> list[dp.OpenItem]:
    """The supplier's debts with money still owed on them; with ``unpromised`` less what
    waiting vouchers already ask for."""
    rows = with_open(SupplierEntry.objects.filter(supplier=supplier, amount__gt=0))
    out = [
        dp.OpenItem(e.pk, e.dated, max(e.open_amount - (e.promised if unpromised else ZERO), ZERO))
        for e in rows
    ]
    return [i for i in out if i.open > 0]


def open_credits(supplier: Supplier) -> list[dp.OpenItem]:
    """Payments and returns the supplier holds that settle no debt yet (advances)."""
    rows = with_open(SupplierEntry.objects.filter(supplier=supplier, amount__lt=0))
    return [i for i in _items(rows) if i.open > 0]


def lock_supplier(supplier_id: int) -> Supplier:
    return Supplier.objects.select_for_update(no_key=True).get(pk=supplier_id)


# --- writing entries -----------------------------------------------------------------------


def _match(pairs: Iterable[tuple[int, int, Decimal]], actor: User) -> None:
    for debt_id, credit_id, amount in pairs:
        SupplierMatch.objects.create(
            debt_id=debt_id, credit_id=credit_id, amount=amount, created_by=actor
        )


def _settle_oldest(supplier: Supplier, actor: User) -> None:
    """Advances settle the oldest debts nobody has promised to pay."""
    _match(
        dp.match_oldest_first(open_credits(supplier), open_debts(supplier, unpromised=True)), actor
    )


def _entry(
    supplier: Supplier,
    kind: EntryKind,
    amount: Decimal,
    actor: User,
    *,
    dated: date | None = None,
    **source: Any,
) -> SupplierEntry:
    return SupplierEntry.objects.create(
        supplier=supplier,
        kind=kind,
        amount=amount,
        dated=dated or timezone.localdate(),
        created_by=actor,
        **source,
    )


def _post_debt(entry: SupplierEntry, *, opening: bool = False) -> None:
    ledger.post(
        dl.post_supplier_debt(entry.pk, entry.supplier_id, entry.amount, opening=opening),
        actor=entry.created_by,
    )


def add_opening(
    supplier: Supplier, amount: Decimal, *, dated: date, note: str, actor: User
) -> SupplierEntry:
    """What was owed to a supplier before its account started, as one debt of its own date
    (several may be entered), or below zero what the supplier already held.

    Raises:
        PermissionRequired: without ``payables.record``.
        DomainError: ``SUPPLIER_ACCOUNTS_NOT_STARTED``, ``OPENING_DATE_INVALID`` (after today),
            ``INVALID_AMOUNT``, ``OPENING_DUPLICATE`` (the same day, amount and note already
            stand; another debt of that day is told apart by its note).
    """
    require_permission(actor, "payables.record")
    value = require_money(amount, "amount")
    if value == 0:
        raise DomainError("INVALID_AMOUNT", "An opening balance is not zero", field="amount")
    if dated > timezone.localdate():
        raise DomainError("OPENING_DATE_INVALID", "An opening balance is not dated after today")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="supplier opening balance"):
        _require_started()
        locked = lock_supplier(supplier.pk)
        if SupplierEntry.objects.filter(
            supplier=locked,
            kind=EntryKind.OPENING,
            amount=value,
            dated=dated,
            note=note.strip()[:500],
            reversal__isnull=True,
        ).exists():
            raise DomainError("OPENING_DUPLICATE", "This opening balance was already entered")
        entry = _entry(
            locked, EntryKind.OPENING, value, actor, dated=dated, note=note.strip()[:500]
        )
        _post_debt(entry, opening=True)
        _settle_oldest(locked, actor)
    return entry


def reverse_opening(entry_id: int, *, reason: str, actor: User) -> SupplierEntry:
    """An opening balance was wrong: an opposite entry undoes it. What was paid of it becomes
    an advance with the supplier.

    Raises:
        PermissionRequired: without ``payables.approve``.
        DomainError: ``REASON_REQUIRED``, ``SUPPLIER_ENTRY_NOT_OPENING``,
            ``SUPPLIER_ENTRY_REVERSED``, ``SUPPLIER_DEBT_PROMISED`` (a waiting voucher pays it).
    """
    require_permission(actor, "payables.approve")
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "Say why the balance is taken back")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="reverse opening balance"):
        supplier_id = SupplierEntry.objects.values_list("supplier_id", flat=True).get(pk=entry_id)
        supplier = lock_supplier(supplier_id)
        entry = with_open(SupplierEntry.objects.filter(pk=entry_id)).get()
        if entry.kind != EntryKind.OPENING:
            raise DomainError(
                "SUPPLIER_ENTRY_NOT_OPENING", "Only an opening balance is taken back here"
            )
        if SupplierEntry.objects.filter(reversal_of=entry).exists():
            raise DomainError("SUPPLIER_ENTRY_REVERSED", "The balance was already taken back")
        if entry.promised > 0:
            raise DomainError(
                "SUPPLIER_DEBT_PROMISED", "A waiting voucher pays this balance: reject it first"
            )
        correction = undo(entry, reason=reason, actor=actor)
        _post_debt(correction, opening=True)
        _settle_oldest(supplier, actor)
    return correction


def undo(entry: SupplierEntry, *, reason: str, actor: User) -> SupplierEntry:
    """The opposite of ``entry``, dated today: its matches are taken back and the two settle
    each other. The caller holds the supplier and posts the ledger entry."""
    side, other = ("debt", "credit") if entry.amount > 0 else ("credit", "debt")
    standing = (
        SupplierMatch.objects.filter(**{side: entry})
        .order_by()
        .values(f"{other}_id")
        .annotate(total=Sum("amount"))
        .order_by(f"{other}_id")
    )
    for row in list(standing):
        if row["total"]:
            pair = {f"{side}_id": entry.pk, f"{other}_id": row[f"{other}_id"]}
            SupplierMatch.objects.create(amount=-row["total"], created_by=actor, **pair)
    correction = _entry(
        entry.supplier,
        EntryKind.REVERSAL,
        -entry.amount,
        actor,
        reversal_of=entry,
        note=reason.strip()[:500],
    )
    debt, credit = (entry, correction) if entry.amount > 0 else (correction, entry)
    _match([(debt.pk, credit.pk, debt.amount)], actor)
    return correction


def add_payment(
    voucher: PaymentVoucher,
    supplier: Supplier,
    bills: Sequence[tuple[int, Decimal]],
    *,
    actor: User,
) -> SupplierEntry:
    """The entry of a paid supplier voucher: it settles the debts it was approved for, the
    rest is an advance. The caller holds ``supplier``.

    Raises:
        DomainError: ``SUPPLIER_DEBT_OVERPAID`` (a debt shrank since the voucher was asked for).
    """
    dp.plan_payment(voucher.amount, open_debts(supplier), bills, allow_advance=True)
    entry = _entry(supplier, EntryKind.PAYMENT, -voucher.amount, actor, voucher=voucher)
    _match([(debt_id, entry.pk, amount) for debt_id, amount in bills], actor)
    return entry


def use_advance(supplier: Supplier, *, actor: User) -> int:
    """Settle the supplier's oldest debts from what it holds; returns how many matches.

    Raises:
        PermissionRequired: without ``payables.record``.
        DomainError: ``SUPPLIER_NOTHING_TO_MATCH``.
    """
    require_permission(actor, "payables.record")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="use supplier advance"):
        locked = lock_supplier(supplier.pk)
        pairs = dp.match_oldest_first(open_credits(locked), open_debts(locked, unpromised=True))
        if not pairs:
            raise DomainError("SUPPLIER_NOTHING_TO_MATCH", "There is no advance or no open debt")
        _match(pairs, actor)
    return len(pairs)


# --- hooks of the pharmacy -----------------------------------------------------------------


def receipt_posted(receipt: GoodsReceipt, *, actor: User) -> SupplierEntry | None:
    """The debt of a receipt just posted, in its transaction; None before the accounts start
    or for goods that cost nothing. Its age counts from the supplier's invoice."""
    _start_lock(shared=True)
    if started() is None or receipt.total_cost <= 0:
        return None
    today = timezone.localdate()
    supplier = lock_supplier(receipt.supplier_id)
    entry = _entry(
        supplier,
        EntryKind.RECEIPT,
        receipt.total_cost,
        actor,
        dated=min(receipt.supplier_invoice_date or today, today),
        receipt=receipt,
    )
    _post_debt(entry)
    _settle_oldest(supplier, actor)
    return entry


def goods_returned(
    adjustment: StockAdjustment, receipt: GoodsReceipt, value: Decimal, *, actor: User
) -> SupplierEntry | None:
    """Goods of a receipt went back to the supplier: it owes ``value`` less, first on that
    receipt, then on its oldest debts. None before the accounts start."""
    _start_lock(shared=True)
    if started() is None or value <= 0:
        return None
    supplier = lock_supplier(receipt.supplier_id)
    entry = _entry(
        supplier,
        EntryKind.RETURN,
        -value,
        actor,
        receipt=receipt,
        adjustment=adjustment,
    )
    _post_debt(entry)
    own = SupplierEntry.objects.filter(receipt=receipt, kind=EntryKind.RECEIPT)
    debts = [i for i in _items(with_open(own)) if i.open > 0]
    _match(dp.match_oldest_first([dp.OpenItem(entry.pk, entry.dated, value)], debts), actor)
    _settle_oldest(supplier, actor)
    return entry
