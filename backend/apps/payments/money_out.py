"""Money leaving the center other than a patient's cash refund (FEATURES 6.13, ADR 0036).

The one place that takes money out of a drawer, the safe or the bank and puts it back when a
payout is reversed. It knows nothing of what is paid: the caller owns the document (a payment
voucher), its approval and its ledger entry, and calls :func:`pay` or :func:`take_back` inside
its own transaction.

* A drawer: the payer's own open shift, locked like a refund, and never more than the cash
  expected in it. The row then lowers (or raises) that shift's expected cash.
* The bank: an active bank, the day of the transfer and a reference that no standing payout of
  that bank has used.
* The safe: no check of what it holds; the center has never recorded a starting balance for it
  (ADR 0006 (i)).

A new kind of payout (a refund by bank transfer, work order G8) adds its ``MoneyOutKind`` and
posts with ``domain.ledger``: money leaves ``MoneyRoute`` the same way whatever it pays for.

Lock order: the shift comes first, so call :func:`lock_drawer` (or :func:`lock_return`) before
locking the document and hand the shift over.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.db import violated_constraint
from apps.core.models import User
from apps.payments import services as payments
from apps.payments.models import Bank, MoneyOut, MoneyOutKind, MoneyRoute, Shift
from domain import payments as dp
from domain import shift as ds
from domain.errors import DomainError

__all__ = ["From", "lock_drawer", "lock_return", "pay", "take_back"]


@dataclass(frozen=True, slots=True)
class From:
    """Where the money is taken from. ``bank`` and ``reference`` only for a bank transfer."""

    route: str
    bank: Bank | None = None
    reference: str = ""
    transfer_date: date | None = None


def lock_drawer(route: str, actor: User) -> Shift | None:
    """The payer's own open shift, locked, when the money leaves a drawer; else None.

    Raises:
        DomainError: ``SHIFT_NOT_OPEN``.
    """
    return payments.lock_own_shift(actor) if route == MoneyRoute.DRAWER else None


def _bank_details(source: From, amount: Decimal) -> dict[str, object]:
    if source.route != MoneyRoute.BANK:
        return {}
    bank = source.bank
    details = dp.validate_payment(
        dp.PaymentMethod.BANK_TRANSFER,
        amount,
        bank=None if bank is None else bank.code,
        reference=source.reference,
    )
    if bank is not None and not bank.active:
        raise DomainError("BANK_INACTIVE", "This bank is not in use", bank=bank.code)
    today = timezone.localdate()
    day = source.transfer_date or today
    if day > today:
        raise DomainError("TRANSFER_DATE_FUTURE", "The transfer is dated after today")
    return {
        "bank": bank,
        "reference": source.reference.strip()[:100],
        "reference_norm": details.reference,
        "transfer_date": day,
    }


def pay(
    *,
    kind: MoneyOutKind,
    source_id: int,
    document: str,
    payee: str,
    amount: Decimal,
    source: From,
    actor: User,
    shift: Shift | None = None,
) -> MoneyOut:
    """Take ``amount`` out for one document. ``shift`` is the drawer :func:`lock_drawer` locked.

    Raises:
        DomainError: ``SHIFT_NOT_OPEN``, ``CASH_INSUFFICIENT``, ``BANK_REQUIRED``,
            ``BANK_INACTIVE``, ``REFERENCE_REQUIRED``, ``TRANSFER_DATE_FUTURE``,
            ``PAYOUT_REFERENCE_USED``.
    """
    if source.route == MoneyRoute.DRAWER:
        shift = shift or payments.lock_own_shift(actor)
        ds.ensure_cash_available(amount, payments.expected_cash(shift))
    else:
        shift = None
    details = _bank_details(source, amount)
    try:
        with transaction.atomic():
            return MoneyOut.objects.create(
                kind=kind,
                source_id=source_id,
                document=document,
                payee=payee[:200],
                route=source.route,
                shift=shift,
                amount=amount,
                moved_by=actor,
                **details,
            )
    except IntegrityError as exc:
        if violated_constraint(exc) == "payments_moneyout_reference_once":
            raise DomainError(
                "PAYOUT_REFERENCE_USED",
                "Another payment from this bank already has this reference",
                reference=source.reference.strip(),
            ) from exc
        raise


def lock_return(route: str, paid_from: int | None, actor: User) -> Shift | None:
    """The drawer that takes returned cash, locked: the shift it left while that is open, else
    the actor's own open shift (invariant 3). None when it returns to the safe or the bank.

    Raises:
        DomainError: ``SHIFT_NOT_OPEN``.
    """
    if route != MoneyRoute.DRAWER:
        return None
    return payments.lock_open_shift(paid_from) or payments.lock_own_shift(actor)


def take_back(paid: MoneyOut, *, route: str, actor: User, shift: Shift | None = None) -> MoneyOut:
    """The money of ``paid`` came back: a row of the opposite amount.

    Bank money comes back to the same bank; cash comes back to the safe or to a drawer
    (``shift`` is the one :func:`lock_return` locked).

    Raises:
        DomainError: ``PAYOUT_RETURN_ROUTE``, ``SHIFT_NOT_OPEN``.
    """
    was_bank = paid.route == MoneyRoute.BANK
    if (route == MoneyRoute.BANK) != was_bank:
        raise DomainError(
            "PAYOUT_RETURN_ROUTE",
            "A bank transfer comes back to its bank, and cash to the safe or a drawer",
        )
    shift = shift or lock_return(route, paid.shift_id, actor)
    return MoneyOut.objects.create(
        kind=paid.kind,
        source_id=paid.source_id,
        document=paid.document,
        payee=paid.payee,
        route=route,
        shift=shift,
        bank=paid.bank if was_bank else None,
        transfer_date=timezone.localdate() if was_bank else None,
        amount=-paid.amount,
        reversal_of=paid,
        moved_by=actor,
    )
