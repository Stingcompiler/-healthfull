"""Two people at once, on separate connections (the pattern of ``payments/test_review_races``)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.catalog.tests.seeding import restore_reference_data
from apps.doctor_shares import services as shares
from apps.doctor_shares.models import DoctorStatement, StatementLine
from apps.doctor_shares.tests.scene import FEB, JAN, Center, at
from apps.ledger.models import JournalEntry
from apps.payments.tests.test_review_races import Held, Other, _code

D = Decimal
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def c() -> Center:
    restore_reference_data()
    return Center()


def test_two_approvals_of_one_statement_post_once(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    draft = c.draft()
    with at(FEB):
        held = Held(
            lambda: shares.approve_statement(draft.pk, actor=c.manager, seen_net=D(400))
        ).start()
        other = Other(
            lambda: shares.approve_statement(draft.pk, actor=c.admin, seen_net=D(400))
        ).start()
        assert not other.finished_within(1), "the second approval did not wait"
        assert _code(held.commit()) == "ok"
        other.thread.join(30)
    assert _code(other.result) == "DOCTOR_STATEMENT_FROZEN"
    assert JournalEntry.objects.filter(source_type="doctor_statement").count() == 1


def test_naming_another_doctor_waits_for_the_approval(c: Center) -> None:
    """The line would otherwise be stated for one doctor and drafted for another."""
    c.rule("40")
    line = c.work("1000.00", by=c.nurse).lines.get().service_line
    shares.record_performer([line.pk], doctor=c.doctor, actor=c.accountant)
    draft = c.draft()
    with at(FEB):
        held = Held(
            lambda: shares.approve_statement(draft.pk, actor=c.manager, seen_net=D(400))
        ).start()
        other = Other(
            lambda: shares.record_performer([line.pk], doctor=c.other, actor=c.accountant)
        ).start()
        assert not other.finished_within(1), "the assignment did not wait"
        assert _code(held.commit()) == "ok"
        other.thread.join(30)
        assert _code(other.result) == "SHARE_LINE_STATED"
        held = Held(lambda: shares.prepare_all(JAN, actor=c.accountant)).start()
        assert held.commit() == 0
    assert StatementLine.objects.filter(service_line=line).count() == 1


def test_two_people_preparing_one_month_share_one_draft(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    with at(FEB):
        held = Held(lambda: shares.prepare_statement(c.doctor, JAN, actor=c.accountant)).start()
        other = Other(lambda: shares.prepare_statement(c.doctor, JAN, actor=c.manager)).start()
        assert not other.finished_within(1), "the second preparation did not wait"
        assert _code(held.commit()) == "ok"
        other.thread.join(30)
    assert _code(other.result) == "ok"
    assert DoctorStatement.objects.get().lines.count() == 1
