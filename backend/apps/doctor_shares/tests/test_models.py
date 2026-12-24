"""The database guards of the doctor share tables (ADR 0035), without the services in front."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
from django.utils import timezone

from apps.core.tests import builders as b
from apps.doctor_shares import services as shares
from apps.doctor_shares.models import DoctorStatement, PerformedBy, ShareRule, StatementLine
from apps.doctor_shares.tests.scene import FEB, JAN, MAR, Center, only_line
from apps.payments.tests import fin

D = Decimal
pytestmark = pytest.mark.django_db


@pytest.fixture
def c() -> Center:
    return Center()


def make_rule(**kw: Any) -> ShareRule:
    fields: dict[str, Any] = {
        "service_kind": "procedure",
        "method": "percent",
        "percent": D(40),
        "basis": "billed",
        "starts_on": JAN,
        **kw,
    }
    fields.setdefault("created_by", b.user())
    return ShareRule.objects.create(**fields)


@pytest.fixture
def january(c: Center) -> DoctorStatement:
    c.rule("40")
    c.work("1000.00")
    return c.approved()


# --- rules -----------------------------------------------------------------------------------


def test_two_rules_of_one_reach_never_share_a_day() -> None:
    doctor, service = b.doctor(), b.service("procedure")
    for reach in (
        {},
        {"doctor": doctor},
        {"service": service},
        {"doctor": doctor, "service": service},
    ):
        first = make_rule(**reach, ends_on=date(2025, 1, 31))
        b.db_rejects(partial(make_rule, **reach, starts_on=date(2025, 1, 31)), "no_overlap")
        make_rule(**reach, starts_on=FEB)
        b.db_rejects(partial(make_rule, **reach, starts_on=MAR), "no_overlap")
        assert first.pk
    make_rule(service_kind="lab")


@pytest.mark.parametrize(
    "bad",
    [
        {"percent": None},
        {"percent": D("100.01")},
        {"percent": D("-1")},
        {"amount": D(5)},
        {"method": "fixed"},
        {"method": "fixed", "percent": None, "amount": D(-1)},
        {"service_kind": "drug"},
        {"basis": "guessed"},
        {"ends_on": date(2024, 12, 31)},
    ],
)
def test_incomplete_rules_are_refused(bad: dict[str, Any]) -> None:
    b.db_rejects(lambda: make_rule(**bad), "doctor_shares_rule|valid")


def test_the_terms_and_past_days_of_a_rule_are_fixed() -> None:
    today = timezone.localdate()
    rule = make_rule()
    of = ShareRule.objects.filter(pk=rule.pk)
    changes: list[dict[str, Any]] = [
        {"percent": D(90)},
        {"basis": "collected"},
        {"starts_on": FEB},
        {"doctor": b.doctor()},
        {"service_kind": "lab"},
        {"ends_on": today - timedelta(days=1)},
    ]
    for change in changes:
        b.db_rejects(partial(of.update, **change), "SHARE_RULE_FIXED")
    b.db_rejects(of.delete, "SHARE_RULE_STARTED")
    of.update(ends_on=today, note="stops today")
    of.update(ends_on=None)
    coming = make_rule(service_kind="lab", starts_on=today + timedelta(days=1))
    coming.delete()


def test_an_ended_rule_never_opens_again() -> None:
    rule = make_rule(ends_on=FEB)
    b.db_rejects(
        lambda: ShareRule.objects.filter(pk=rule.pk).update(ends_on=None), "SHARE_RULE_FIXED"
    )


def test_no_rule_starts_in_an_approved_month(c: Center, january: DoctorStatement) -> None:
    for doctor in (None, c.doctor):
        b.db_rejects(
            partial(make_rule, doctor=doctor, service_kind="lab", starts_on=date(2025, 1, 31)),
            "SHARE_RULE_PERIOD_CLOSED",
        )
    make_rule(doctor=c.other, service_kind="lab")
    make_rule(service_kind="lab", starts_on=FEB)


# --- approved statements ---------------------------------------------------------------------


def test_an_approved_statement_and_its_lines_never_change(
    c: Center, january: DoctorStatement
) -> None:
    statement = DoctorStatement.objects.filter(pk=january.pk)
    line = StatementLine.objects.filter(statement=january)
    changes: list[dict[str, Any]] = [
        {"net": D(1), "lines_total": D(1)},
        {"status": "draft"},
        {"doctor": c.other},
    ]
    for change in changes:
        b.db_rejects(partial(statement.update, **change), "DOCTOR_STATEMENT_FROZEN")
    b.db_rejects(statement.delete, "DOCTOR_STATEMENT_FROZEN")
    b.db_rejects(lambda: line.update(frozen=False), "DOCTOR_STATEMENT_FROZEN")
    b.db_rejects(lambda: line.update(share=D(1), share_total=D(1)), "DOCTOR_STATEMENT_FROZEN")
    b.db_rejects(line.delete, "DOCTOR_STATEMENT_FROZEN")
    # Nothing is added to it either.
    extra = only_line(january)
    extra.pk, extra.line_no = None, 2
    extra._state.adding = True
    b.db_rejects(extra.save, "DOCTOR_STATEMENT_FROZEN")


def _copy(line: StatementLine, statement: DoctorStatement, **changes: Any) -> StatementLine:
    fields = {
        f.attname: getattr(line, f.attname)
        for f in StatementLine._meta.concrete_fields
        if f.attname not in ("id", "statement_id")
    }
    return StatementLine(**{**fields, "statement_id": statement.pk, **changes})


def test_a_share_is_given_once(c: Center, january: DoctorStatement) -> None:
    """The backstop for two approvals at once: the second earning of a line cannot freeze."""
    c.work("500.00", by=c.other)
    other = c.draft(doctor=c.other)
    again = _copy(only_line(january), other, line_no=2, frozen=False)
    again.save()
    b.db_rejects(lambda: other.lines.update(frozen=True), "doctor_shares_line_given_once")


def _force_approval(statement: DoctorStatement, approver: Any, **changes: Any) -> None:
    """Approve in SQL terms only, skipping the service."""
    statement.lines.update(frozen=True)
    DoctorStatement.objects.filter(pk=statement.pk).update(
        status="approved",
        number=f"X{b.n()}",
        approved_by=approver,
        approved_at=timezone.now(),
        **changes,
    )


def test_an_approval_must_add_up(c: Center) -> None:
    c.rule("40")
    c.work("1000.00", "500.00")
    draft = c.draft()
    with b.deferred_checks_fire("DOCTOR_STATEMENT_SELF_APPROVAL"):
        _force_approval(draft, c.doctor.user)
    with b.deferred_checks_fire("DOCTOR_STATEMENT_MISMATCH"):
        _force_approval(draft, c.manager, lines_total=D(1), net=D(1))
    with b.deferred_checks_fire("DOCTOR_STATEMENT_MISMATCH"):
        _force_approval(draft, c.manager, carried_in=D(-1), net=D(599))
    with b.deferred_checks_fire("DOCTOR_STATEMENT_MISMATCH"):
        _force_approval(draft, c.manager, line_count=1)
    with b.deferred_checks_fire("DOCTOR_STATEMENT_EMPTY"):
        draft.lines.all().delete()
        _force_approval(draft, c.manager)
    with b.deferred_checks_fire("DOCTOR_STATEMENT_MISMATCH"):  # a line left open
        draft.lines.filter(line_no=1).update(frozen=True)
        DoctorStatement.objects.filter(pk=draft.pk).update(
            status="approved", number="X", approved_by=c.manager, approved_at=timezone.now()
        )
    with b.deferred_checks_fire(rejects=False):
        _force_approval(draft, c.manager)


def test_a_change_continues_from_what_was_given(c: Center, january: DoctorStatement) -> None:
    c.work("1000.00", day=FEB)
    draft = c.draft(FEB)
    first = only_line(january)
    wrong = _copy(
        first,
        draft,
        line_no=2,
        frozen=False,
        sequence=2,
        original_id=first.pk,
        share_before=D(100),
        share=D(300),
    )
    totals = {"line_count": 2, "lines_total": D(700), "net": D(700)}
    with b.deferred_checks_fire("DOCTOR_STATEMENT_MISMATCH"):
        wrong.save()
        _force_approval(draft, c.manager, **totals)


def test_the_first_statement_of_a_doctor_is_the_first(c: Center) -> None:
    """An earlier month never slips in behind an approved one."""
    c.rule("40")
    c.work("1000.00", day=FEB)
    c.approved(FEB)
    c.work("1000.00")
    late = DoctorStatement.objects.create(
        doctor=c.doctor,
        period_start=JAN,
        period_end=date(2025, 1, 31),
        prepared_by=c.accountant,
        prepared_at=timezone.now(),
        line_count=1,
        lines_total=D(1),
        net=D(1),
    )
    b.db_rejects(lambda: _force_approval(late, c.manager), "doctor_shares_statement_one_first")


def test_a_statement_is_approved_after_its_month(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    draft = c.draft(on=date(2025, 1, 20))
    with pytest.raises(Exception, match="doctor_shares_statement_after_its_month"):
        DoctorStatement.objects.filter(pk=draft.pk).update(
            status="approved",
            number="X",
            approved_by=c.manager,
            # 23:30 in Khartoum on the 31st is still January there.
            approved_at="2025-01-31T21:30:00Z",
        )


def test_the_performer_is_fixed_once_stated(c: Center) -> None:
    c.rule("40")
    line = c.work("1000.00", by=c.nurse).lines.get().service_line
    shares.record_performer([line.pk], doctor=c.doctor, actor=c.accountant)
    c.approved()
    row = PerformedBy.objects.filter(service_line=line)
    b.db_rejects(lambda: row.update(doctor=c.other), "SHARE_LINE_STATED")
    b.db_rejects(row.delete, "SHARE_LINE_STATED")
    assert fin.refreshed(row.get()).doctor == c.doctor
