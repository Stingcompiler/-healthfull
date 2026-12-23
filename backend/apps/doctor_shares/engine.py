"""What a doctor earned by the end of a month, from the documents (ADR 0035). Reads only.

**Who performed a line** (:func:`performing_doctor`), never who asked for it:

* consultation fee: the doctor who finished the consultation; when the user who finished it is
  not a doctor, the doctor of the queue entry they finished;
* procedure: the user who pressed "done"; lab test: the user who approved the result; both only
  when that user is a doctor;
* otherwise ``PerformedBy``, what a person recorded. Until then the line is *unassigned*: it is
  listed (:func:`unassigned`) and earns nobody anything.

**The money** is read as it stood at the end of the month: invoices and credit notes approved
by then, allocations of confirmed payments, payer payments received (a cheque once cleared).
Whatever happens later belongs to a later statement.

:func:`compute` runs a fixed number of queries whatever the number of lines.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from django.db.models import (
    BigIntegerField,
    Case,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    When,
)
from django.db.models.expressions import RawSQL
from django.utils import timezone

from apps.billing.models import CreditNoteLine, DocumentStatus, InvoiceLine
from apps.claims.models import (
    ClaimLine,
    ClaimStatus,
    PayerPaymentAllocation,
    PayerPaymentMethod,
    Resolution,
)
from apps.core.models import DoctorProfile
from apps.doctor_shares.models import ShareRule, StatementLine
from apps.ledger.models import JournalEntry
from apps.ledger.models import SourceType as LedgerSource
from apps.orders.models import BillingStatus, FulfilmentStatus, OrderSource, ServiceLine
from apps.payments.models import Allocation, PaymentMethod
from apps.visits.models import QueueEntry, QueueStatus
from domain import doctor_share as ds
from domain.money import ZERO

__all__ = [
    "Gain",
    "Plan",
    "as_domain",
    "compute",
    "day_starts",
    "performed_lines",
    "performing_doctor",
    "rule_book",
    "unassigned",
]


def day_starts(day: date) -> datetime:
    """Midnight at the start of ``day`` in the center's time zone."""
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


def _in(ids: Collection[int]) -> RawSQL:
    """``IN (SELECT unnest(array))``: one parameter however many ids there are."""
    return RawSQL("SELECT unnest(%s::bigint[])", [list(ids)])


# --- rules -----------------------------------------------------------------------------------


def as_domain(rule: ShareRule) -> ds.ShareRule:
    return ds.ShareRule(
        id=rule.pk or 0,
        kind=rule.service_kind,
        terms=ds.Terms(
            ds.ShareMethod(rule.method),
            ds.ShareBasis(rule.basis),
            percent=rule.percent,
            amount=rule.amount,
        ),
        starts_on=rule.starts_on,
        ends_on=rule.ends_on,
        doctor_id=rule.doctor_id,
        service_id=rule.service_id,
    )


def rule_book(rules: Iterable[ShareRule] | None = None) -> ds.RuleBook:
    return ds.RuleBook(as_domain(r) for r in (ShareRule.objects.all() if rules is None else rules))


# --- who performed ---------------------------------------------------------------------------


def performing_doctor() -> Case:
    """The id of the doctor who performed a ``ServiceLine``, or NULL (module docstring)."""
    finished = (
        # Finishing an entry performs the fee in the same transaction: the last entry done by
        # then is the one that performed it, whatever consultations the visit had later.
        QueueEntry.objects.filter(
            visit_id=OuterRef("visit_id"),
            status=QueueStatus.DONE,
            done_at__lte=OuterRef("performed_at"),
        )
        .order_by("-done_at", "-id")
        .values("doctor_id")[:1]
    )
    return Case(
        When(share_performer__isnull=False, then=F("share_performer__doctor_id")),
        When(
            performed_by__doctor_profile__isnull=False,
            then=F("performed_by__doctor_profile__id"),
        ),
        When(order_source=OrderSource.CONSULTATION_FEE, then=Subquery(finished)),
        default=None,
        output_field=BigIntegerField(),
    )


def performed_lines(rules: Iterable[ShareRule], *, before: datetime) -> QuerySet[Any]:
    """Lines performed before ``before`` on a day some rule covers their service, each with its
    ``performer`` (doctor id or NULL). Which rule governs one is for the rule book to say: a
    rule may be another doctor's."""
    reach = Q(pk__in=[])
    spans = {(r.service_id, r.service_kind, r.starts_on, r.ends_on) for r in rules}
    for service_id, kind, start, end in spans:
        days = Q(performed_at__gte=day_starts(start))
        if end is not None:
            days &= Q(performed_at__lt=day_starts(ds.next_day(end)))
        reach |= days & (Q(service_id=service_id) if service_id else Q(kind=kind))
    return (
        ServiceLine.objects.filter(
            reach,
            fulfilment_status=FulfilmentStatus.PERFORMED,
            performed_at__lt=before,
            kind__in=sorted(ds.SHARE_KINDS),
        )
        .annotate(performer=performing_doctor())
        .order_by()
    )


def unassigned(rules: Iterable[ShareRule], *, before: datetime) -> QuerySet[Any]:
    """Performed lines a rule could reward if somebody said which doctor performed them.
    Lines credited in full have nothing left to earn, and lines a person marked "no doctor"
    are answered."""
    return (
        performed_lines(rules, before=before)
        .filter(performer__isnull=True, share_performer__isnull=True)
        .exclude(billing_status=BillingStatus.CREDITED)
    )


# --- what was earned -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Gain:
    """One statement line to be: what service line ``service_line_id`` gives now."""

    service_line_id: int
    invoice_line_id: int
    rule_id: int
    sequence: int
    original_id: int | None
    units: int
    net: Decimal
    base: Decimal
    total: Decimal
    before: Decimal

    @property
    def share(self) -> Decimal:
        return self.total - self.before


@dataclass(frozen=True, slots=True)
class Plan:
    """The lines of a statement. ``waiting``: lines whose money has not all come in, on rules
    that share collected money."""

    gains: tuple[Gain, ...] = ()
    waiting: int = 0


@dataclass(frozen=True, slots=True)
class _Given:
    """What approved statements already gave for a service line."""

    sequence: int
    original_id: int
    rule_id: int
    total: Decimal


def _given(doctor: DoctorProfile) -> dict[int, _Given]:
    rows = (
        StatementLine.objects.filter(frozen=True, statement__doctor=doctor)
        .order_by("service_line_id", "-sequence")
        .distinct("service_line_id")
        .values_list("service_line_id", "sequence", "pk", "original_id", "rule_id", "share_total")
    )
    return {
        line: _Given(sequence, original or pk, rule, total)
        for line, sequence, pk, original, rule, total in rows
    }


_SHARES = ("quantity", "gross", "discount", "payer_share", "patient_share")


def _credits(invoice_lines: Collection[int], before: datetime) -> dict[int, dict[str, Decimal]]:
    rows = (
        CreditNoteLine.objects.filter(
            invoice_line__in=_in(invoice_lines),
            credit_note__status=DocumentStatus.APPROVED,
            credit_note__approved_at__lt=before,
        )
        .values("invoice_line_id")
        .annotate(**{f"credited_{name}": Sum(name) for name in _SHARES})
    )
    return {
        row["invoice_line_id"]: {name: row[f"credited_{name}"] for name in _SHARES} for row in rows
    }


_NOTHING = dict.fromkeys(_SHARES, ZERO)


def _confirmed_money(invoices: Collection[int], before: datetime) -> dict[int, Decimal]:
    """Patient money on each invoice at ``before``: cash and patient credit at once, a transfer,
    QR or card payment from its confirmation (its ledger entry, which a later rejection leaves
    in place; the rejection's own rows then take the money off again)."""
    confirmed = JournalEntry.objects.filter(
        source_type=LedgerSource.TRANSFER_CONFIRM,
        source_id=OuterRef("payment_id"),
        posted_at__lt=before,
    )
    rows = (
        Allocation.objects.filter(invoice__in=_in(invoices), created_at__lt=before)
        .filter(
            Q(payment__method__in=[PaymentMethod.CASH, PaymentMethod.PATIENT_CREDIT])
            | Q(Exists(confirmed))
        )
        .values("invoice_id")
        .annotate(total=Sum("amount"))
        .values_list("invoice_id", "total")
    )
    return dict(rows)


def _payer_money(invoice_lines: Collection[int], before: datetime) -> dict[int, Decimal]:
    """Payer money received for each invoice line at ``before`` (invariant 7: nothing else makes
    a payer share collected). A cheque counts from the moment it cleared."""
    rows = (
        PayerPaymentAllocation.objects.filter(
            claim_line__invoice_line__in=_in(invoice_lines), created_at__lt=before
        )
        .exclude(
            Q(payer_payment__method=PayerPaymentMethod.CHEQUE)
            & (Q(payer_payment__cleared_at__isnull=True) | Q(payer_payment__cleared_at__gte=before))
        )
        .values("claim_line__invoice_line_id")
        .annotate(total=Sum("amount"))
        .values_list("claim_line__invoice_line_id", "total")
    )
    return dict(rows)


def _rebilled(invoice_lines: Collection[int], before: datetime) -> dict[int, Decimal]:
    """Rejected payer share the patient owes instead, per invoice line, at ``before``."""
    rows = (
        ClaimLine.objects.filter(
            invoice_line__in=_in(invoice_lines),
            resolution=Resolution.REBILLED,
            resolved_at__lt=before,
        )
        .exclude(claim__status=ClaimStatus.VOID)
        .values("invoice_line_id")
        .annotate(total=Sum("rejected_amount"))
        .values_list("invoice_line_id", "total")
    )
    return dict(rows)


def _collected(rows: list[dict[str, Any]], before: datetime) -> dict[int, Decimal]:
    """Money received for each invoice line of ``rows``: the patient's, which pays an invoice's
    lines in line order, and the payer's."""
    invoices = {row["invoice_id"] for row in rows}
    if not invoices:
        return {}
    by_invoice: dict[int, list[tuple[int, Decimal]]] = defaultdict(list)
    siblings = list(
        InvoiceLine.objects.filter(invoice__in=_in(invoices), frozen=True)
        .order_by("invoice_id", "line_no")
        .values_list("invoice_id", "pk", "patient_share")
    )
    ids = [pk for _, pk, _ in siblings]
    credited = _credits(ids, before)
    rebilled = _rebilled(ids, before)
    for invoice_id, pk, share in siblings:
        due = share - credited.get(pk, _NOTHING)["patient_share"] + rebilled.get(pk, ZERO)
        by_invoice[invoice_id].append((pk, due))
    received = _confirmed_money(invoices, before)
    out = _payer_money([row["pk"] for row in rows], before)
    for invoice_id, lines in by_invoice.items():
        held = ds.fill_in_order([due for _, due in lines], received.get(invoice_id, ZERO))
        for (pk, _), part in zip(lines, held, strict=True):
            if part:
                out[pk] = out.get(pk, ZERO) + part
    return out


def compute(doctor: DoctorProfile, period_end: date) -> Plan:
    """What ``doctor`` earned through ``period_end`` that no approved statement gave yet, and what
    must be taken back. Lines of earlier months that were billed, collected or assigned late are
    included: nothing earned is ever lost between two statements."""
    before = day_starts(ds.next_day(period_end))
    rules = [r for r in ShareRule.objects.all() if r.doctor_id in (None, doctor.pk)]
    given = _given(doctor)
    if not rules and not given:
        return Plan()
    book = rule_book(rules)
    terms = {r.pk: as_domain(r).terms for r in rules}

    given_elsewhere = StatementLine.objects.filter(
        service_line=OuterRef("pk"), frozen=True
    ).exclude(statement__doctor=doctor)
    mine = set(
        performed_lines(rules, before=before)
        .filter(performer=doctor.pk)
        .exclude(Exists(given_elsewhere))
        .values_list("pk", flat=True)
    )
    rows = list(
        InvoiceLine.objects.filter(
            service_line__in=_in(mine | given.keys()),
            frozen=True,
            invoice__approved_at__lt=before,
        )
        .order_by("service_line__performed_at", "service_line_id")
        .values(
            "pk",
            "invoice_id",
            "service_line_id",
            *_SHARES,
            line_service=F("service_line__service_id"),
            line_kind=F("service_line__kind"),
            performed_at=F("service_line__performed_at"),
        )
    )
    governed: list[tuple[dict[str, Any], int]] = []
    for row in rows:
        known = given.get(row["service_line_id"])
        if known is not None:
            governed.append((row, known.rule_id))
            continue
        rule = book.find(
            doctor_id=doctor.pk,
            service_id=row["line_service"],
            kind=row["line_kind"],
            day=timezone.localdate(row["performed_at"]),
        )
        if rule is not None:
            governed.append((row, rule.id))

    on_collected = [r for r, pk in governed if terms[pk].basis is ds.ShareBasis.COLLECTED]
    collected = _collected(on_collected, before)
    credited = _credits([row["pk"] for row, _ in governed], before)
    gains: list[Gain] = []
    waiting = 0
    for row, rule_id in governed:
        back = credited.get(row["pk"], _NOTHING)
        net = row["gross"] - row["discount"] - (back["gross"] - back["discount"])
        money = ds.LineMoney(
            units=int(row["quantity"] - back["quantity"]),
            net=net,
            collected=min(max(collected.get(row["pk"], ZERO), ZERO), net),
        )
        now = ds.earned(terms[rule_id], money)
        if terms[rule_id].basis is ds.ShareBasis.COLLECTED and money.collected < money.net:
            waiting += 1
        known = given.get(row["service_line_id"])
        before_share = known.total if known else ZERO
        if now.share == before_share:
            continue
        gains.append(
            Gain(
                service_line_id=row["service_line_id"],
                invoice_line_id=row["pk"],
                rule_id=rule_id,
                sequence=known.sequence + 1 if known else 1,
                original_id=known.original_id if known else None,
                units=money.units,
                net=net,
                base=now.base,
                total=now.share,
                before=before_share,
            )
        )
    return Plan(tuple(gains), waiting)
