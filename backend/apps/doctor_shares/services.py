"""Doctor fee share: rules, performing doctors and monthly statements (FEATURES 5.14, 12.12).

The rules of the money are ``domain.doctor_share``; what was earned is read by
``apps.doctor_shares.engine``; this module owns the transactions. Every command that could
change what a doctor earns locks the doctor's row first (:func:`_lock_doctors`), so a rule, an
assignment and an approval of one doctor never overlap; the database refuses the rest
(``apps.doctor_shares.models``).

Nothing here pays anybody. What an approved statement owes is :attr:`DoctorStatement.amount_due`
and the doctor's balance is :func:`payable_balance` (ledger ``DOCTOR_PAYABLE``); paying it is a
debit of that account (work order G6).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from decimal import Decimal

import pghistory
from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Service
from apps.core.models import DoctorProfile, User
from apps.core.services import next_number, require_permission
from apps.doctor_shares import engine
from apps.doctor_shares.models import (
    DoctorStatement,
    PerformedBy,
    ShareRule,
    StatementLine,
    StatementStatus,
)
from apps.ledger import services as ledger
from apps.orders.models import FulfilmentStatus, ServiceLine
from domain import doctor_share as ds
from domain import ledger as dl
from domain.errors import DomainError
from domain.money import ZERO

__all__ = [
    "approve_statement",
    "cancel_rule",
    "carry_performer",
    "create_rule",
    "discard_statement",
    "end_rule",
    "payable_balance",
    "prepare_all",
    "prepare_statement",
    "record_performer",
]


def _lock_doctors(doctor_ids: Iterable[int] | None) -> None:
    """Lock these doctors, or every doctor (None), in id order until the transaction ends."""
    qs = DoctorProfile.objects.select_for_update(no_key=True).order_by("pk")
    if doctor_ids is not None:
        qs = qs.filter(pk__in=set(doctor_ids))
    list(qs.values_list("pk", flat=True))


# --- rules -----------------------------------------------------------------------------------


def _closed_through(doctor_id: int | None) -> date | None:
    """Last day of the latest approved statement among the doctors a rule reaches."""
    qs = DoctorStatement.objects.filter(status=StatementStatus.APPROVED)
    if doctor_id is not None:
        qs = qs.filter(doctor_id=doctor_id)
    return qs.order_by("-period_end").values_list("period_end", flat=True).first()


def create_rule(
    *,
    actor: User,
    method: str,
    basis: str,
    starts_on: date,
    percent: Decimal | None = None,
    amount: Decimal | None = None,
    doctor: DoctorProfile | None = None,
    service: Service | None = None,
    service_kind: str = "",
    ends_on: date | None = None,
    note: str = "",
    replace: bool = False,
) -> ShareRule:
    """A new dated rule for one service, or a whole kind of service.

    ``replace``: the rule of the same doctor and services in force on ``starts_on`` ends the day
    before, in the same transaction (a changed percentage).

    Raises:
        PermissionRequired: without ``doctor_shares.manage_rules``.
        DomainError: ``SHARE_RULE_INVALID``, ``SHARE_RULE_OVERLAP``,
            ``SHARE_RULE_CHANGES_EARNED``, ``SHARE_RULE_PERIOD_CLOSED``, ``SHARE_RULE_END_PAST``
            (replacing a rule that already covered today: start tomorrow).
    """
    require_permission(actor, "doctor_shares.manage_rules")
    rule = ShareRule(
        doctor=doctor,
        service=service,
        service_kind=service.kind if service is not None else service_kind,
        method=method,
        percent=percent,
        amount=amount,
        basis=basis,
        starts_on=starts_on,
        ends_on=ends_on,
        note=note.strip(),
        created_by=actor,
    )
    wanted = engine.as_domain(rule)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="doctor share rule"):
        _lock_doctors(None if doctor is None else [doctor.pk])
        if replace:
            _end_replaced(wanted, actor)
        ds.check_new_rule(
            wanted,
            [engine.as_domain(r) for r in ShareRule.objects.all()],
            today=timezone.localdate(),
            closed_through=_closed_through(rule.doctor_id),
        )
        rule.save()
    return rule


def _end_replaced(wanted: ds.ShareRule, actor: User) -> None:
    for old in ShareRule.objects.select_for_update().order_by("pk"):
        current = engine.as_domain(old)
        if (
            current.reach == wanted.reach
            and current.starts_on < wanted.starts_on
            and current.in_force(wanted.starts_on)
        ):
            _end(old, wanted.starts_on - timedelta(days=1), actor)


def _end(rule: ShareRule, last_day: date, actor: User, others: Iterable[ds.ShareRule] = ()) -> None:
    ds.check_rule_end(engine.as_domain(rule), last_day, today=timezone.localdate(), others=others)
    rule.ends_on = last_day
    rule.ended_by = actor
    rule.ended_at = timezone.now()
    rule.save(update_fields=["ends_on", "ended_by", "ended_at"])


def end_rule(rule_id: int, *, last_day: date, actor: User) -> ShareRule:
    """The rule covers ``last_day`` (today or later) and nothing after it.

    Raises:
        PermissionRequired: without ``doctor_shares.manage_rules``.
        DomainError: ``SHARE_RULE_ENDED``, ``SHARE_RULE_END_PAST``, ``SHARE_RULE_INVALID``,
            ``SHARE_RULE_OVERLAP`` (its end moved later, over a rule that follows it).
    """
    require_permission(actor, "doctor_shares.manage_rules")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="end doctor share rule"):
        rule = _lock_rule(rule_id)
        others = [engine.as_domain(r) for r in ShareRule.objects.exclude(pk=rule.pk)]
        _end(rule, last_day, actor, others)
    return rule


def cancel_rule(rule_id: int, *, actor: User) -> None:
    """Remove a rule that has not started. Its history stays in the audit trail.

    Raises:
        PermissionRequired: without ``doctor_shares.manage_rules``.
        DomainError: ``SHARE_RULE_STARTED``.
    """
    require_permission(actor, "doctor_shares.manage_rules")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="cancel doctor share rule"):
        rule = _lock_rule(rule_id)
        ds.check_rule_cancel(engine.as_domain(rule), today=timezone.localdate())
        rule.delete()


def _lock_rule(rule_id: int) -> ShareRule:
    doctor_id = ShareRule.objects.values_list("doctor_id", flat=True).get(pk=rule_id)
    _lock_doctors(None if doctor_id is None else [doctor_id])
    return ShareRule.objects.select_for_update().get(pk=rule_id)


# --- who performed ---------------------------------------------------------------------------


def record_performer(
    line_ids: Sequence[int], *, doctor: DoctorProfile | None, actor: User, note: str = ""
) -> int:
    """Say which doctor performed these lines, or that none did (``doctor`` None).

    Only for lines whose own records name no doctor. A mistake is corrected by recording it
    again until the line is on an approved statement. Returns how many lines were recorded.

    Raises:
        PermissionRequired: without ``doctor_shares.prepare``.
        DomainError: ``SHARE_LINES_REQUIRED``, ``SHARE_LINE_NOT_PERFORMED``,
            ``SHARE_LINE_HAS_DOCTOR``, ``SHARE_LINE_STATED``, ``SHARE_SELF_ASSIGNMENT``.
    """
    require_permission(actor, "doctor_shares.prepare")
    ids = sorted(set(line_ids))
    if not ids:
        raise DomainError("SHARE_LINES_REQUIRED", "Choose the services first")
    if doctor is not None and doctor.user_id == actor.pk:
        raise DomainError("SHARE_SELF_ASSIGNMENT", "Nobody assigns services to themselves")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="performing doctor"):
        # The rows first: the doctors they name now cannot change while those are locked.
        recorded = {
            r.service_line_id: r
            for r in PerformedBy.objects.select_for_update()
            .filter(service_line__in=ids)
            .order_by("pk")
        }
        involved = {r.doctor_id for r in recorded.values() if r.doctor_id is not None}
        _lock_doctors(involved if doctor is None else involved | {doctor.pk})
        lines = {
            line.pk: line
            for line in ServiceLine.objects.filter(pk__in=ids).annotate(
                performer=engine.performing_doctor()
            )
        }
        stated = set(
            StatementLine.objects.filter(service_line__in=ids, frozen=True).values_list(
                "service_line_id", flat=True
            )
        )
        for pk in ids:
            line = lines.get(pk)
            if (
                line is None
                or line.fulfilment_status != FulfilmentStatus.PERFORMED
                or line.kind not in ds.SHARE_KINDS
            ):
                raise DomainError(
                    "SHARE_LINE_NOT_PERFORMED", "The service was not performed", line=pk
                )
            if pk in stated:
                raise DomainError(
                    "SHARE_LINE_STATED", "The service is on an approved statement", line=pk
                )
            if pk not in recorded and line.performer is not None:
                raise DomainError(
                    "SHARE_LINE_HAS_DOCTOR", "The records already name its doctor", line=pk
                )
        now = timezone.now()
        for pk in ids:
            row = recorded.get(pk) or PerformedBy(service_line_id=pk)
            row.doctor = doctor
            row.note = note.strip()
            row.recorded_by = actor
            row.recorded_at = now
            row.save()
    return len(ids)


def carry_performer(old: ServiceLine, new: ServiceLine) -> None:
    """A correction bills a performed line again (``ServiceLine.replaces``): the doctor recorded
    for the original performed the replacement too. Lines whose own records name the doctor
    need nothing: the replacement copies them."""
    recorded = PerformedBy.objects.filter(service_line=old).first()
    if recorded is not None:
        PerformedBy.objects.create(
            service_line=new,
            doctor_id=recorded.doctor_id,
            note=recorded.note,
            recorded_by_id=recorded.recorded_by_id,
            recorded_at=recorded.recorded_at,
        )


# --- statements ------------------------------------------------------------------------------


def _last_approved(doctor_id: int) -> DoctorStatement | None:
    return (
        DoctorStatement.objects.filter(doctor_id=doctor_id, status=StatementStatus.APPROVED)
        .order_by("-period_start")
        .first()
    )


def _signature(statement: DoctorStatement) -> list[tuple[object, ...]]:
    return list(
        statement.lines.order_by("line_no").values_list(
            "service_line_id",
            "invoice_line_id",
            "rule_id",
            "sequence",
            "original_id",
            "units",
            "net_amount",
            "base_amount",
            "share_total",
            "share_before",
        )
    )


def _gain_signature(plan: engine.Plan) -> list[tuple[object, ...]]:
    return [
        (
            g.service_line_id,
            g.invoice_line_id,
            g.rule_id,
            g.sequence,
            g.original_id,
            g.units,
            g.net,
            g.base,
            g.total,
            g.before,
        )
        for g in plan.gains
    ]


def _write_draft(statement: DoctorStatement, plan: engine.Plan) -> None:
    """Replace the lines and totals of a draft with ``plan``."""
    last = _last_approved(statement.doctor_id)
    totals = ds.statement_totals(
        (g.share for g in plan.gains), previous_net=last.net if last else None
    )
    statement.previous = last
    statement.line_count = len(plan.gains)
    statement.waiting_count = plan.waiting
    statement.lines_total = totals.lines_total
    statement.carried_in = totals.carried_in
    statement.net = totals.net
    statement.prepared_at = timezone.now()
    statement.save()
    statement.lines.all().delete()
    StatementLine.objects.bulk_create(
        [
            StatementLine(
                statement=statement,
                line_no=no,
                service_line_id=g.service_line_id,
                invoice_line_id=g.invoice_line_id,
                rule_id=g.rule_id,
                sequence=g.sequence,
                original_id=g.original_id,
                units=g.units,
                net_amount=g.net,
                base_amount=g.base,
                share_total=g.total,
                share_before=g.before,
                share=g.share,
            )
            for no, g in enumerate(plan.gains, start=1)
        ],
        batch_size=1000,
    )


def prepare_statement(doctor: DoctorProfile, month: date, *, actor: User) -> DoctorStatement:
    """The draft of a doctor's month, new or brought up to date. The current month may be
    prepared to see where it stands; it is approved only once it is over.

    Raises:
        PermissionRequired: without ``doctor_shares.prepare``.
        DomainError: ``DOCTOR_STATEMENT_NOT_STARTED`` (a month to come),
            ``DOCTOR_STATEMENT_FROZEN`` (already approved), ``DOCTOR_STATEMENT_PASSED`` (a later
            month is approved: what was missed is on the next one), ``DOCTOR_STATEMENT_DRAFT_OPEN``
            (a draft of another month), ``DOCTOR_STATEMENT_EMPTY``.
    """
    require_permission(actor, "doctor_shares.prepare")
    start, end = ds.month_start(month), ds.month_end(month)
    if start > timezone.localdate():
        raise DomainError("DOCTOR_STATEMENT_NOT_STARTED", "The month has not started")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="prepare doctor statement"):
        _lock_doctors([doctor.pk])
        last = _last_approved(doctor.pk)
        if last is not None and last.period_start >= start:
            raise DomainError(
                "DOCTOR_STATEMENT_FROZEN"
                if last.period_start == start
                else "DOCTOR_STATEMENT_PASSED",
                "A statement of this month or a later one is approved",
                last_month=last.period_start.isoformat(),
            )
        draft = DoctorStatement.objects.filter(doctor=doctor, status=StatementStatus.DRAFT).first()
        if draft is not None and draft.period_start != start:
            raise DomainError(
                "DOCTOR_STATEMENT_DRAFT_OPEN",
                "Approve or discard the doctor's draft of another month first",
                month=draft.period_start.isoformat(),
            )
        plan = engine.compute(doctor, end)
        if not plan.gains and draft is None:
            raise DomainError("DOCTOR_STATEMENT_EMPTY", "The doctor earned nothing to state")
        statement = draft or DoctorStatement(
            doctor=doctor, period_start=start, period_end=end, prepared_by=actor
        )
        statement.prepared_by = actor
        _write_draft(statement, plan)
    return statement


#: What makes :func:`prepare_all` pass over a doctor rather than stop.
_SKIPPED = frozenset(
    {
        "DOCTOR_STATEMENT_EMPTY",
        "DOCTOR_STATEMENT_FROZEN",
        "DOCTOR_STATEMENT_PASSED",
        "DOCTOR_STATEMENT_DRAFT_OPEN",
    }
)


def prepare_all(month: date, *, actor: User) -> int:
    """Drafts for every doctor who earned something in the month; returns how many. Doctors whose
    month is approved, or who have a draft of another month, are left as they are."""
    require_permission(actor, "doctor_shares.prepare")
    prepared = 0
    for doctor in DoctorProfile.objects.order_by("pk"):
        try:
            prepare_statement(doctor, month, actor=actor)
        except DomainError as exc:
            if exc.code not in _SKIPPED:
                raise
        else:
            prepared += 1
    return prepared


def _lock_statement(statement_id: int) -> DoctorStatement:
    doctor_id = DoctorStatement.objects.values_list("doctor_id", flat=True).get(pk=statement_id)
    _lock_doctors([doctor_id])
    statement = (
        DoctorStatement.objects.select_for_update(of=("self",))
        .select_related("doctor")
        .get(pk=statement_id)
    )
    if statement.status != StatementStatus.DRAFT:
        raise DomainError("DOCTOR_STATEMENT_FROZEN", "The statement is approved")
    return statement


def approve_statement(statement_id: int, *, actor: User, seen_net: Decimal) -> DoctorStatement:
    """Freeze and number a draft and post what the center owes the doctor.

    The statement is worked out again first. If it differs from the draft, or the draft is no
    longer the one the approver saw (``seen_net``), the draft is brought up to date and the
    approval refused: nobody approves an amount they did not see.

    Raises:
        PermissionRequired: without ``doctor_shares.approve``.
        DomainError: ``DOCTOR_STATEMENT_FROZEN``, ``DOCTOR_STATEMENT_SELF_APPROVAL``,
            ``DOCTOR_STATEMENT_PERIOD_OPEN``, ``DOCTOR_STATEMENT_CHANGED``,
            ``DOCTOR_STATEMENT_EMPTY``.
    """
    require_permission(actor, "doctor_shares.approve")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="approve doctor statement"):
        statement = _lock_statement(statement_id)
        ds.require_independent_approver(
            approver_id=actor.pk, doctor_user_id=statement.doctor.user_id
        )
        ds.require_period_over(statement.period_end, today=timezone.localdate())
        plan = engine.compute(statement.doctor, statement.period_end)
        changed = _gain_signature(plan) != _signature(statement)
        if changed:
            _write_draft(statement, plan)
        elif statement.net == seen_net:
            if not plan.gains:
                raise DomainError("DOCTOR_STATEMENT_EMPTY", "The statement has no lines")
            _freeze(statement, actor)
            return statement
    raise DomainError(
        "DOCTOR_STATEMENT_CHANGED",
        "The statement changed since it was shown: check the new amounts",
        net=str(statement.net),
        seen_net=str(seen_net),
    )


def _freeze(statement: DoctorStatement, actor: User) -> None:
    now = timezone.now()
    statement.lines.update(frozen=True)
    statement.status = StatementStatus.APPROVED
    statement.number = next_number("DRS", on=timezone.localdate(now))
    statement.approved_by = actor
    statement.approved_at = now
    statement.save(update_fields=["status", "number", "approved_by", "approved_at"])
    ledger.post(
        dl.post_doctor_share(statement.pk, statement.doctor_id, statement.lines_total),
        actor=actor,
    )


def discard_statement(statement_id: int, *, actor: User) -> None:
    """Delete a draft; what it listed stays to be stated.

    Raises:
        PermissionRequired: without ``doctor_shares.prepare``.
        DomainError: ``DOCTOR_STATEMENT_FROZEN``.
    """
    require_permission(actor, "doctor_shares.prepare")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="discard doctor statement"):
        _lock_statement(statement_id).delete()


# --- what is owed ----------------------------------------------------------------------------


def payable_balance(doctor: DoctorProfile) -> Decimal:
    """What the center owes the doctor now: approved shares less what was paid. Negative when
    reversals exceed what they earned since (their next statement starts from it)."""
    return ledger.account_balance("DOCTOR_PAYABLE", doctor=doctor) + ZERO
