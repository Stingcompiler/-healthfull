"""Refunds paid by bank transfer (FEATURES 6.14, ADR 0038).

The same document, source and approval as a cash refund (``services``); only the way the money
leaves differs:

1. :func:`request_transfer` names the recipient's account in the request, so whoever approves
   approves the account. :func:`change_method` replaces a cash request (also an approved one the
   drawer cannot pay) by a transfer, or back: a new request that needs its own approval.
2. :func:`start_sending`: one person takes the approved refund to the bank's app. From here
   nobody else can send, refuse or replace it, and its credit cannot be spent.
3. :func:`complete_sending` records the bank, its reference and day: the money leaves ``BANK``
   (``money_out.pay``), never a drawer, in no shift. Or :func:`release_sending` with a reason:
   nothing was sent, and the refund waits again.
4. :func:`reverse_transfer`: the bank returned the money. A linked record today; the refund stays
   as it was, and its credit note can be refunded again by a new request.

Lock order: patient, then the refund (as ``services``). No shift is involved.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pghistory
from django.db import transaction
from django.utils import timezone

from apps.billing.models import CreditNote
from apps.core.models import ReasonCode, User
from apps.core.services import require_permission
from apps.ledger import services as ledger
from apps.orders import services as orders
from apps.patients import services as patients
from apps.patients.models import Patient
from apps.payments import money_out
from apps.payments import services as payments
from apps.payments.models import (
    Allocation,
    AllocationKind,
    Bank,
    MoneyOut,
    MoneyOutKind,
    MoneyRoute,
    Payment,
    Refund,
    RefundMethod,
    RefundRecipient,
    RefundReversal,
    RefundStatus,
)
from domain import ledger as dl
from domain import refund as dr
from domain.errors import DomainError

__all__ = [
    "METHOD_CHANGED",
    "To",
    "change_method",
    "complete_sending",
    "release_sending",
    "request_transfer",
    "reverse_transfer",
    "start_sending",
]


#: The decision note of a request :func:`change_method` replaced; screens translate it.
METHOD_CHANGED = "METHOD_CHANGED"


@dataclass(frozen=True, slots=True, repr=False)
class To:
    """The recipient as typed. ``explanation``: whose account it is and why, when it is not the
    payer's. Kept out of ``repr``: it is personal data."""

    name: str
    bank_name: str
    account: str
    explanation: str = ""


def _senders(credit_note: CreditNote) -> list[str]:
    """Who sent the transfers whose money the credit note released: as the cashier recorded it,
    and as the bank's statement says for a transfer confirmed with a deposit."""
    paid = Payment.objects.filter(
        pk__in=Allocation.objects.filter(
            credit_note=credit_note, kind=AllocationKind.DEALLOCATION
        ).values("payment_id")
    ).values_list("sender_name", "bank_match__deposit__sender")
    return [patients.normalize_text(name) for pair in paid for name in pair if name]


def _add_recipient(refund: Refund, credit_note: CreditNote, to: To) -> None:
    recipient = dr.validate_recipient(to.name, to.bank_name, to.account)
    explanation = " ".join(to.explanation.split())[:300]
    differs = dr.require_known_payer(
        patients.normalize_text(recipient.name),
        senders=_senders(credit_note),
        patient=[
            patients.normalize_text(name)
            for name in (refund.patient.full_name_ar, refund.patient.full_name_en)
            if name
        ],
        explanation=explanation,
    )
    RefundRecipient.objects.create(
        refund=refund,
        name=recipient.name,
        bank_name=recipient.bank_name,
        account=recipient.account,
        differs=differs,
        differs_note=explanation if differs else "",
    )


def request_transfer(
    patient: Patient,
    amount: Decimal,
    *,
    credit_note: CreditNote,
    to: To,
    actor: User,
    reason: ReasonCode | str | None,
    note: str = "",
) -> Refund:
    """Ask for a refund to be sent to an account, from credit a credit note created.

    Raises:
        PermissionRequired: the actor lacks ``payments.request_refund``.
        DomainError: ``REFUND_RECIPIENT_INVALID``, ``REFUND_RECIPIENT_DIFFERS`` (not the payer's
            name and no explanation), and those of ``services.request_refund``.
    """
    require_permission(actor, "payments.request_refund")
    with transaction.atomic():
        refund = payments.open_refund_for_credit_note(
            patient,
            amount,
            credit_note=credit_note,
            requested_by=actor,
            reason=reason,
            note=note,
            method=RefundMethod.BANK_TRANSFER,
        )
        _add_recipient(refund, credit_note, to)
    return refund


def change_method(refund_id: int, *, to: To | None, actor: User) -> Refund:
    """Pay a refund that has not left yet the other way: by transfer to ``to``, or in cash when
    None. The old request is refused, naming its successor, and a new one of the same amount and
    reason waits for approval: nobody approved this account, or cash from this drawer.

    Raises:
        PermissionRequired: the actor lacks ``payments.request_refund``.
        DomainError: ``REFUND_BEING_SENT``, ``REFUND_NOT_REQUESTED`` (already paid or refused),
            ``REFUND_METHOD_DIFFERS`` (it is paid that way already), and the recipient's errors.
    """
    require_permission(actor, "payments.request_refund")
    method = RefundMethod.CASH if to is None else RefundMethod.BANK_TRANSFER
    patient_id = Refund.objects.values_list("patient_id", flat=True).get(pk=refund_id)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="change refund method"):
        orders.lock_patient(patient_id)
        old = payments.lock_refund(refund_id)
        payments.require_refund_step(old, RefundStatus.REJECTED)
        if old.method == method:
            raise DomainError("REFUND_METHOD_DIFFERS", "This refund is already paid that way")
        credit_note = old.credit_note
        if credit_note is None:
            raise DomainError("REFUND_SOURCE_INVALID", "A refund needs its credit note")
        old.status = RefundStatus.REJECTED
        old.decided_by = actor
        old.decided_at = timezone.now()
        old.decision_note = METHOD_CHANGED
        old.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
        new = payments.open_refund_for_credit_note(
            old.patient,
            old.amount,
            credit_note=credit_note,
            requested_by=actor,
            reason=old.reason_code,
            note=f"{old.reason_note} ({old.number})".strip(),
            service_line=old.service_line,
            method=method,
        )
        if to is not None:
            _add_recipient(new, credit_note, to)
    return new


def start_sending(refund_id: int, *, actor: User) -> Refund:
    """Take an approved refund to the bank's app: from now on it is this person's to send.

    The credit is checked here, before any money leaves, and is held back until the transfer is
    recorded or given up.

    Raises:
        PermissionRequired: the actor lacks ``payments.send_refund``.
        DomainError: ``REFUND_METHOD_DIFFERS`` (a cash refund), ``REFUND_NOT_APPROVED``,
            ``REFUND_BEING_SENT``, ``REFUND_EXCEEDS_CREDIT``, ``REFUND_EXCEEDS_SOURCE``.
    """
    require_permission(actor, "payments.send_refund")
    patient_id = Refund.objects.values_list("patient_id", flat=True).get(pk=refund_id)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="start sending refund"):
        orders.lock_patient(patient_id)
        refund = payments.lock_refund(refund_id)
        if refund.method != RefundMethod.BANK_TRANSFER:
            raise DomainError("REFUND_METHOD_DIFFERS", "This refund is paid in cash")
        payments.require_refund_step(refund, RefundStatus.SENDING)
        payments.check_refund(refund, payments.decision_of(refund))
        refund.status = RefundStatus.SENDING
        refund.sending_by = actor
        refund.sending_at = timezone.now()
        refund.save(update_fields=["status", "sending_by", "sending_at"])
    return refund


def _sending(refund_id: int) -> Refund:
    refund = payments.lock_refund(refund_id)
    if refund.status != RefundStatus.SENDING:
        raise DomainError("REFUND_NOT_SENDING", "Nobody is sending this refund")
    return refund


def complete_sending(
    refund_id: int,
    *,
    bank: Bank | None,
    reference: str,
    transfer_date: date | None = None,
    actor: User,
) -> Refund:
    """The transfer was made: record its bank, reference and day. The credit is not checked
    again: the money has left, and the books must say so even if a payment behind it bounced in
    between (the loss was reported then, ADR 0015).

    Whoever may send refunds may record it, so a transfer is not lost when its sender leaves.

    Raises:
        PermissionRequired: the actor lacks ``payments.send_refund``.
        DomainError: ``REFUND_NOT_SENDING`` and the bank errors of ``money_out.pay``
            (``PAYOUT_REFERENCE_USED`` among them).
    """
    require_permission(actor, "payments.send_refund")
    patient_id = Refund.objects.values_list("patient_id", flat=True).get(pk=refund_id)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="record refund transfer"):
        orders.lock_patient(patient_id)
        refund = _sending(refund_id)
        money = money_out.pay(
            kind=MoneyOutKind.REFUND,
            source_id=refund.pk,
            document=refund.number,
            payee=refund.patient.file_no,  # the recipient's name stays in RefundRecipient
            amount=refund.amount,
            source=money_out.From(MoneyRoute.BANK, bank, reference, transfer_date),
            actor=actor,
        )
        refund.status = RefundStatus.PAID
        refund.money = money
        refund.paid_by = actor
        refund.paid_at = timezone.now()
        refund.save(update_fields=["status", "money", "paid_by", "paid_at"])
        ledger.post(
            dl.post_refund_transfer(refund.pk, refund.patient_id, refund.amount), actor=actor
        )
    return refund


def release_sending(refund_id: int, *, note: str, actor: User) -> Refund:
    """Nothing was sent (the app refused, the account is wrong): the refund waits again.

    Raises:
        PermissionRequired: the actor lacks ``payments.send_refund``.
        DomainError: ``REASON_REQUIRED``, ``REFUND_NOT_SENDING``.
    """
    require_permission(actor, "payments.send_refund")
    text = note.strip()
    if not text:
        raise DomainError("REASON_REQUIRED", "Say why the refund was not sent")
    patient_id = Refund.objects.values_list("patient_id", flat=True).get(pk=refund_id)
    with (
        transaction.atomic(),
        pghistory.context(user=actor.pk, reason=f"refund not sent: {text}"),
    ):
        orders.lock_patient(patient_id)
        refund = _sending(refund_id)
        refund.status = RefundStatus.APPROVED
        refund.sending_by = None
        refund.sending_at = None
        refund.save(update_fields=["status", "sending_by", "sending_at"])
    return refund


def reverse_transfer(refund_id: int, *, reason: str, actor: User) -> Refund:
    """The bank returned a refund's transfer: the money is back in the bank and is the patient's
    credit again, today. Another refund is a new request.

    Raises:
        PermissionRequired: the actor lacks ``payments.approve_refund``.
        DomainError: ``REASON_REQUIRED``, ``REFUND_NOT_REVERSIBLE``, ``REFUND_REVERSED``.
    """
    require_permission(actor, "payments.approve_refund")
    text = reason.strip()
    if not text:
        raise DomainError("REASON_REQUIRED", "Say why the transfer came back")
    patient_id = Refund.objects.values_list("patient_id", flat=True).get(pk=refund_id)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="refund transfer returned"):
        orders.lock_patient(patient_id)
        refund = payments.lock_refund(refund_id)
        dr.require_reversible(
            dr.RefundMethod(refund.method),
            dr.RefundStatus(refund.status),
            reversed_=RefundReversal.objects.filter(refund=refund).exists(),
        )
        money = money_out.take_back(
            MoneyOut.objects.get(refund=refund), route=MoneyRoute.BANK, actor=actor
        )
        RefundReversal.objects.create(
            refund=refund, reason=text[:500], approved_by=actor, money=money
        )
        ledger.post(
            dl.post_refund_transfer(refund.pk, refund.patient_id, refund.amount, reversal=True),
            actor=actor,
        )
    return refund
