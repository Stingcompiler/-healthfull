"""Doctor statements through the real services: who earned, on what money, once (ADR 0035)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.errors import PermissionRequired
from apps.claims import services as claims
from apps.claims.models import PayerPayment
from apps.core.models import DoctorProfile
from apps.core.tests import builders as b
from apps.doctor_shares import engine
from apps.doctor_shares import services as shares
from apps.doctor_shares.models import DoctorStatement, PerformedBy, ShareRule
from apps.doctor_shares.tests.scene import (
    APR,
    FEB,
    JAN,
    MAR,
    Center,
    at,
    only_line,
    shares_of,
)
from apps.ledger import services as ledger
from apps.ledger.models import JournalEntry
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.payments import services as pay
from apps.payments.models import Bank
from apps.payments.tests import fin
from apps.visits import services as visits
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db


@pytest.fixture
def c() -> Center:
    return Center()


def refused(code: str, fn: Any, *args: Any, **kw: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        fn(*args, **kw)
    assert caught.value.code == code
    return caught.value


# --- off until a rule exists -----------------------------------------------------------------


def test_without_rules_nothing_is_stated_listed_or_posted(c: Center) -> None:
    c.work("1000.00")
    c.work("500.00", by=c.nurse)
    entries = JournalEntry.objects.count()
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)
    with at(FEB):
        assert shares.prepare_all(JAN, actor=c.accountant) == 0
        assert not engine.unassigned([], before=engine.day_starts(FEB)).exists()
    assert not DoctorStatement.objects.exists()
    assert JournalEntry.objects.count() == entries


def test_work_before_the_first_day_of_a_rule_earns_nothing(c: Center) -> None:
    c.work("1000.00", day=date(2025, 1, 9))
    c.rule("40", on=date(2025, 1, 10))
    c.work("200.00", day=date(2025, 1, 10))
    assert shares_of(c.draft()) == [D("80.00")]


# --- who performed ---------------------------------------------------------------------------


def test_the_performing_doctor_earns_never_the_requesting_one(c: Center) -> None:
    c.rule("40")
    with at(JAN):
        visit = fin.visit()
        fin.order(visit, c.other.user, fin.priced("procedure", "1000.00"))
    with at(JAN):
        invoice = fin.invoice(visit, c.admin)
    c.pays(invoice)
    c.performs(invoice, by=c.doctor)
    assert c.draft().net == D("400.00")
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN, doctor=c.other)


def test_a_line_performed_by_a_nurse_is_unassigned_until_somebody_says_who(c: Center) -> None:
    c.rule("40")
    invoice = c.work("1000.00", by=c.nurse)
    line = invoice.lines.get().service_line
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)
    waiting = engine.unassigned(ShareRule.objects.all(), before=engine.day_starts(FEB))
    assert [ln.pk for ln in waiting] == [line.pk]

    shares.record_performer([line.pk], doctor=c.doctor, actor=c.accountant)
    assert not waiting.all().exists()
    assert c.draft().net == D("400.00")
    # A mistake is corrected while no approved statement holds the line.
    shares.record_performer([line.pk], doctor=c.other, actor=c.accountant)
    assert c.draft().line_count == 0
    shares.discard_statement(DoctorStatement.objects.get().pk, actor=c.accountant)
    assert c.approved(doctor=c.other).net == D("400.00")
    refused(
        "SHARE_LINE_STATED",
        shares.record_performer,
        [line.pk],
        doctor=c.doctor,
        actor=c.accountant,
    )


def test_no_doctor_performed_it_is_an_answer(c: Center) -> None:
    c.rule("40")
    line = c.work("1000.00", by=c.nurse).lines.get().service_line
    shares.record_performer([line.pk], doctor=None, actor=c.accountant, note="nurse only")
    assert not engine.unassigned(ShareRule.objects.all(), before=engine.day_starts(FEB)).exists()
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)


def test_naming_the_performer_is_checked(c: Center) -> None:
    c.rule("40")
    by_doctor = c.work("1000.00").lines.get().service_line
    pending = c.billed("10.00").lines.get().service_line
    by_nurse = c.work("1000.00", by=c.nurse).lines.get().service_line
    say = shares.record_performer
    refused("SHARE_LINES_REQUIRED", say, [], doctor=c.other, actor=c.accountant)
    refused("SHARE_LINE_HAS_DOCTOR", say, [by_doctor.pk], doctor=c.other, actor=c.accountant)
    refused("SHARE_LINE_NOT_PERFORMED", say, [pending.pk], doctor=c.other, actor=c.accountant)
    refused("SHARE_LINE_NOT_PERFORMED", say, [10**9], doctor=c.other, actor=c.accountant)
    boss = DoctorProfile.objects.create(user=c.manager, department=b.department())
    refused("SHARE_SELF_ASSIGNMENT", say, [by_nurse.pk], doctor=boss, actor=c.manager)
    with pytest.raises(PermissionRequired):
        say([by_nurse.pk], doctor=c.other, actor=c.doctor.user)
    # One bad line refuses them all.
    refused(
        "SHARE_LINE_HAS_DOCTOR",
        say,
        [by_nurse.pk, by_doctor.pk],
        doctor=c.other,
        actor=c.accountant,
    )
    assert not PerformedBy.objects.exists()


def _consultation(c: Center, *, finished_by: Any, day: date = JAN) -> ServiceLine:
    fee = fin.priced("consultation", "300.00")
    DoctorProfile.objects.filter(pk=c.doctor.pk).update(consultation_service=fee)
    c.doctor.refresh_from_db()
    with at(day):
        visit = visits.create_visit(patient=fin.patient(), actor=c.admin, doctor=c.doctor)
        invoice = fin.invoice(visit, c.admin)
    c.pays(invoice, day=day)
    with at(day, 12):
        entry = visit.queue_entries.get()
        entry = visits.call_patient(entry, actor=finished_by)
        entry = visits.start_consultation(entry, actor=finished_by)
        visits.finish_consultation(entry, actor=finished_by)
    return invoice.lines.get().service_line


def test_a_consultation_is_the_doctors_even_when_a_clerk_closes_it(c: Center) -> None:
    c.rule("50", service_kind="consultation")
    _consultation(c, finished_by=c.doctor.user)
    line = _consultation(c, finished_by=c.admin)
    assert line.performed_by == c.admin
    assert shares_of(c.draft()) == [D("150.00"), D("150.00")]


# --- the billed basis ------------------------------------------------------------------------


def test_billed_is_net_of_discount_and_ignores_payment(c: Center) -> None:
    c.rule("40")
    c.performs(c.billed("1000.00", discount="250.00"))  # never paid
    line = only_line(c.approved())
    assert (line.net_amount, line.base_amount, line.share) == (D(750), D(750), D(300))


def test_a_fixed_share_is_per_unit_and_never_more_than_the_money(c: Center) -> None:
    c.rule(amount=D("120.00"))
    c.work("200.00", quantity=3)
    c.work("100.00")
    assert shares_of(c.draft()) == [D("360.00"), D("100.00")]


def test_free_work_earns_nothing(c: Center) -> None:
    c.rule(amount=D("120.00"))
    c.performs(c.billed("200.00", discount="200.00"))
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)


def test_a_later_price_or_rule_never_touches_what_was_stated(c: Center) -> None:
    service = fin.priced("procedure", "1000.00")
    c.rule("40", ends_on=FEB)
    c.work(service=service)
    january = c.approved()
    fin.set_price(service, "5000.00", on=FEB)
    c.rule("10", on=FEB, starts_on=date(2025, 2, 2))
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, FEB)  # nothing about January changed
    c.work(service=service, day=date(2025, 2, 2))
    assert c.approved(FEB).net == D("500.00")
    assert fin.refreshed(january).net == D("400.00")


# --- the collected basis ---------------------------------------------------------------------


def test_collected_follows_the_money_as_it_comes(c: Center) -> None:
    c.rule("40", basis="collected")
    invoice = c.billed("1000.00")
    c.performs(invoice)
    c.pays(invoice, "250.00")
    january = c.approved()
    line = only_line(january)
    assert (line.net_amount, line.base_amount, line.share) == (D(1000), D(250), D(100))
    assert january.waiting_count == 1

    c.pays(invoice, "750.00", day=FEB)
    february = c.approved(FEB)
    line = only_line(february)
    assert (line.sequence, line.original) == (2, only_line(january))
    assert (line.share_total, line.share_before, line.share) == (D(400), D(100), D(300))
    assert february.waiting_count == 0


def test_payment_fills_the_lines_of_an_invoice_in_order(c: Center) -> None:
    c.rule("50", basis="collected")
    invoice = c.billed("100.00", "200.00")
    c.performs(invoice)
    c.pays(invoice, "150.00")
    assert [ln.base_amount for ln in c.draft().lines.all()] == [D(100), D(50)]


def test_a_pending_transfer_is_not_collected_until_confirmed(c: Center) -> None:
    c.rule("40", basis="collected")
    invoice = c.billed("1000.00")
    transfer = c.pays(invoice, method="bank_transfer")
    c.performs(invoice)
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)
    with at(FEB):
        pay.confirm_transfer(transfer, actor=c.accountant, note="on the statement")
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN, on=MAR)  # it came in February
    assert c.approved(FEB).net == D("400.00")


def test_a_bounced_transfer_takes_the_share_back_in_the_current_month(c: Center) -> None:
    c.rule("40", basis="collected")
    invoice = c.billed("1000.00")
    transfer = c.pays(invoice, method="bank_transfer")
    c.performs(invoice)
    with at(JAN, 14):
        pay.confirm_transfer(transfer, actor=c.accountant, note="on the statement")
    january = c.approved()
    assert january.net == D("400.00")
    with at(FEB):
        pay.reject_transfer(
            fin.refreshed(transfer), actor=c.accountant, reason=b.reason("transfer_reject")
        )
    february = c.approved(FEB)
    line = only_line(february)
    assert (line.share, line.original_id) == (D(-400), only_line(january).pk)
    assert february.net == D("-400.00")
    assert february.amount_due == D("0.00")
    assert fin.refreshed(january).net == D("400.00")


def test_a_payer_share_is_collected_when_the_payer_pays(c: Center) -> None:
    """Invariant 7."""
    c.rule("40", basis="collected")
    payer = fin.payer(percent="70")
    invoice = c.billed("1000.00", payer=payer)
    c.pays(invoice)
    c.performs(invoice)
    assert c.approved().net == D("120.00")  # 40% of the patient's 300

    with at(FEB):
        claim = claims.build_claim(
            payer=payer, period_start=JAN, period_end=JAN, actor=c.accountant
        )
        claims.submit_claim(claim, actor=c.accountant)
        claims.record_responses(
            claim,
            [claims.ClaimResponse(claim.lines.get().pk, D("700.00"))],
            actor=c.accountant,
        )
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, FEB)  # accepted is not paid
    with at(MAR):
        cheque = claims.record_payer_payment(
            payer=payer,
            amount=D("700.00"),
            received_on=MAR,
            actor=c.accountant,
            method="cheque",
            bank=Bank.objects.get(code="BOK"),
            reference="CH1",
        )
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, MAR)  # not cleared
    with at(APR):
        claims.clear_payer_cheque(PayerPayment.objects.get(pk=cheque.pk), actor=c.accountant)
    assert c.approved(APR).net == D("280.00")


def _answered(c: Center, payer: Any, accepted: str) -> Any:
    claim = claims.build_claim(payer=payer, period_start=JAN, period_end=JAN, actor=c.accountant)
    claims.submit_claim(claim, actor=c.accountant)
    claims.record_responses(
        claim,
        [claims.ClaimResponse(claim.lines.get().pk, D(accepted), "not covered")],
        actor=c.accountant,
    )
    return claim.lines.get()


@pytest.mark.parametrize("basis", ["billed", "collected"])
def test_a_written_off_payer_share(c: Center, basis: str) -> None:
    """Billed: earned all the same. Collected: that money never came."""
    c.rule("40", basis=basis)
    payer = fin.payer(percent="70")
    invoice = c.billed("1000.00", payer=payer)
    c.pays(invoice)
    c.performs(invoice)
    with at(JAN, 15):
        claims.resolve_rejection(
            _answered(c, payer, "0.00"),
            resolution="written_off",
            actor=c.accountant,
            reason_code="NOT_COVERED",
            approver=c.manager,
        )
    assert c.draft().net == (D("400.00") if basis == "billed" else D("120.00"))


def test_a_rebilled_payer_share_counts_when_the_patient_pays_it(c: Center) -> None:
    c.rule("40", basis="collected")
    payer = fin.payer(percent="70")
    invoice = c.billed("1000.00", payer=payer)
    c.pays(invoice)
    c.performs(invoice)
    with at(JAN, 15):
        claims.resolve_rejection(
            _answered(c, payer, "0.00"),
            resolution="rebilled",
            actor=c.accountant,
            reason_code="NOT_COVERED",
            approver=c.manager,
        )
    assert c.approved().net == D("120.00")
    c.pays(invoice, "700.00", day=FEB)
    assert c.approved(FEB).net == D("280.00")


# --- taking back -----------------------------------------------------------------------------


@pytest.mark.parametrize("basis", ["billed", "collected"])
def test_a_credit_note_takes_back_its_part_and_the_balance_is_carried(
    c: Center, basis: str
) -> None:
    c.rule("40", basis=basis)
    invoice = c.work("1000.00", quantity=2)
    january = c.approved()
    assert january.net == D("800.00")

    c.credits(invoice, day=FEB)
    february = c.approved(FEB)
    line = only_line(february)
    assert (line.units, line.net_amount, line.share_total) == (1, D(1000), D(400))
    assert (line.share, line.original_id) == (D(-400), only_line(january).pk)
    assert (february.net, february.amount_due) == (D(-400), D(0))

    c.work("3000.00", day=MAR)
    march = c.approved(MAR)
    assert (march.lines_total, march.carried_in, march.net) == (D(1200), D(-400), D(800))
    assert march.previous == february
    assert shares.payable_balance(c.doctor) == D(800) - D(400) + D(1200)


def test_credited_before_the_statement_is_never_earned(c: Center) -> None:
    c.rule("40")
    invoice = c.work("1000.00")
    c.credits(invoice, day=JAN)
    refused("DOCTOR_STATEMENT_EMPTY", c.draft, JAN)


def test_a_corrected_line_moves_the_share_to_the_new_bill(c: Center) -> None:
    """Credit and rebill: the share leaves the old line and comes back on the replacement, for
    the same doctor, also when a person had to name the doctor."""
    c.rule("40")
    invoice = c.work("1000.00", by=c.nurse)
    line = invoice.lines.get().service_line
    shares.record_performer([line.pk], doctor=c.doctor, actor=c.accountant)
    c.approved()
    c.credits(invoice, day=FEB, rebill=True)
    replacement = ServiceLine.objects.get(replaces=line)
    assert replacement.share_performer.doctor == c.doctor
    with at(FEB, 14):
        fin.invoice(invoice.visit, c.admin, [replacement])
    assert sorted(shares_of(c.approved(FEB))) == [D("-400.00"), D("400.00")]


def test_work_billed_late_is_on_the_next_statement(c: Center) -> None:
    c.rule("40")
    c.work("100.00")
    with at(JAN):
        visit = fin.visit()
        [line] = fin.order(visit, c.admin, fin.priced("procedure", "1000.00"))
        orders.authorize_perform_first(
            [line], actor=c.admin, reason=b.reason("perform_first"), note="allowed"
        )
        orders.perform_line(line, c.doctor.user)
    assert c.approved().net == D("40.00")
    with at(FEB):
        fin.invoice(visit, c.admin)
    # Nothing in February itself, and February skipped altogether: March picks it up.
    assert c.approved(MAR).net == D("400.00")


# --- approval --------------------------------------------------------------------------------


def test_approval_freezes_numbers_and_posts(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    draft = c.draft()
    assert draft.number is None
    before = JournalEntry.objects.count()
    statement = c.approve(draft)
    assert statement.number == "DRS-2025-000001"
    assert statement.lines.filter(frozen=False).count() == 0
    entry = JournalEntry.objects.get(source_type="doctor_statement", source_id=statement.pk)
    assert JournalEntry.objects.count() == before + 1
    assert entry.entry_date == FEB
    assert {(ln.account.code, ln.debit, ln.credit, ln.doctor_id) for ln in entry.lines.all()} == {
        ("DOCTOR_SHARE", D("400.00"), D("0.00"), c.doctor.pk),
        ("DOCTOR_PAYABLE", D("0.00"), D("400.00"), c.doctor.pk),
    }
    fin.assert_books_balance()
    refused("DOCTOR_STATEMENT_FROZEN", c.approve, statement)
    refused("DOCTOR_STATEMENT_FROZEN", c.draft, JAN)
    refused("DOCTOR_STATEMENT_FROZEN", shares.discard_statement, statement.pk, actor=c.accountant)


def test_the_doctor_concerned_never_approves(c: Center) -> None:
    boss = DoctorProfile.objects.create(user=c.manager, department=b.department())
    c.rule("40")
    c.work("1000.00", by=boss)
    draft = c.draft(doctor=boss)
    refused("DOCTOR_STATEMENT_SELF_APPROVAL", c.approve, draft, actor=c.manager)
    assert c.approve(draft, actor=c.admin).net == D("400.00")


def test_approval_needs_the_month_over_and_the_permission(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    draft = c.draft(on=date(2025, 1, 31))
    with at(date(2025, 1, 31), 23):
        refused(
            "DOCTOR_STATEMENT_PERIOD_OPEN",
            shares.approve_statement,
            draft.pk,
            actor=c.manager,
            seen_net=draft.net,
        )
    with pytest.raises(PermissionRequired):
        c.approve(draft, actor=c.accountant)
    refused("DOCTOR_STATEMENT_NOT_STARTED", c.draft, MAR, on=FEB)


def test_nobody_approves_an_amount_they_did_not_see(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    draft = c.draft(on=date(2025, 1, 20))
    c.work("500.00", day=date(2025, 1, 25))
    error = refused("DOCTOR_STATEMENT_CHANGED", c.approve, draft)
    assert (error.details["seen_net"], error.details["net"]) == ("400.00", "600.00")
    # The draft was brought up to date and waits for a second look.
    assert fin.refreshed(draft).net == D("600.00")
    refused("DOCTOR_STATEMENT_CHANGED", c.approve, draft, seen=D("400.00"))
    assert c.approve(fin.refreshed(draft)).net == D("600.00")


def test_months_go_forward_one_draft_at_a_time(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    c.work("1000.00", day=FEB)
    c.draft(JAN)
    refused("DOCTOR_STATEMENT_DRAFT_OPEN", c.draft, FEB)
    shares.discard_statement(DoctorStatement.objects.get().pk, actor=c.accountant)
    assert c.approved(FEB).net == D("800.00")
    refused("DOCTOR_STATEMENT_PASSED", c.draft, JAN, on=MAR)


def test_prepare_all_drafts_every_doctor_who_earned(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    c.work("500.00", by=c.other)
    c.new_doctor()
    with at(FEB):
        assert shares.prepare_all(JAN, actor=c.accountant) == 2
        assert shares.prepare_all(JAN, actor=c.accountant) == 2  # brought up to date
    c.approve(DoctorStatement.objects.get(doctor=c.other))
    with at(FEB):
        assert shares.prepare_all(JAN, actor=c.accountant) == 1
    assert {s.net for s in DoctorStatement.objects.all()} == {D("400.00"), D("200.00")}


# --- rules -----------------------------------------------------------------------------------


def test_the_nearest_rule_wins(c: Center) -> None:
    """The doctor's own rule before everybody's, then the service's before its kind's."""
    special, own = fin.priced("procedure", "1000.00"), fin.priced("procedure", "1000.00")
    c.rule("50", doctor=c.doctor, service=own)
    c.rule("30", doctor=c.doctor)
    c.rule("20", service=special)
    c.rule("10")
    c.work(service=own)
    c.work(service=special)
    c.work("1000.00")
    assert shares_of(c.draft()) == [D("500.00"), D("300.00"), D("300.00")]
    c.work(service=own, by=c.other)
    c.work(service=special, by=c.other)
    assert shares_of(c.draft(doctor=c.other)) == [D("100.00"), D("200.00")]


def test_overlaps_are_refused_and_a_replacement_ends_the_old_rule(c: Center) -> None:
    """On the real clock: only days to come may be taken from a rule."""
    today = timezone.localdate()
    new: dict[str, Any] = {
        "actor": c.manager,
        "method": "percent",
        "percent": D(50),
        "basis": "billed",
        "service_kind": "procedure",
        "starts_on": today + timedelta(days=5),
    }
    old = c.rule("40")
    refused("SHARE_RULE_OVERLAP", shares.create_rule, **new)
    refused("SHARE_RULE_END_PAST", shares.create_rule, **{**new, "starts_on": today}, replace=True)
    replacement = shares.create_rule(**new, replace=True)
    old.refresh_from_db()
    assert (old.ends_on, old.ended_by) == (today + timedelta(days=4), c.manager)
    assert replacement.ends_on is None
    # Moved back over the rule that follows it: refused. Shortened: allowed.
    refused(
        "SHARE_RULE_OVERLAP",
        shares.end_rule,
        old.pk,
        last_day=today + timedelta(days=9),
        actor=c.manager,
    )
    shares.end_rule(old.pk, last_day=today, actor=c.manager)
    shares.cancel_rule(replacement.pk, actor=c.manager)
    assert list(ShareRule.objects.all()) == [old]


def test_a_rule_never_changes_what_is_earned_or_stated(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    # A stronger rule from today would change today's work, earned under the first one.
    refused("SHARE_RULE_CHANGES_EARNED", c.rule, "50", doctor=c.doctor)
    c.approved()
    # Within an approved month, for the doctor or for everybody.
    for kw in ({}, {"doctor": c.doctor}):
        refused(
            "SHARE_RULE_PERIOD_CLOSED",
            c.rule,
            "50",
            on=date(2025, 1, 20),
            service_kind="lab",
            **kw,
        )
    c.rule("50", on=date(2025, 1, 20), service_kind="lab", doctor=c.other)


def test_only_a_rule_to_come_is_cancelled(c: Center) -> None:
    started = c.rule("40")
    with at(JAN):
        refused("SHARE_RULE_STARTED", shares.cancel_rule, started.pk, actor=c.manager)
    with pytest.raises(PermissionRequired):
        shares.end_rule(started.pk, last_day=JAN, actor=c.accountant)


def test_an_ended_rule_still_governs_its_own_lines(c: Center) -> None:
    rule = c.rule("40", ends_on=date(2025, 1, 31))
    invoice = c.work("1000.00", quantity=2)
    c.work("1000.00", day=FEB)  # after its last day
    c.approved()
    c.credits(invoice, day=MAR)
    line = only_line(c.approved(MAR))
    assert (line.rule_id, line.share) == (rule.pk, D("-400.00"))


# --- scale -----------------------------------------------------------------------------------


def test_queries_do_not_grow_with_the_lines(c: Center, django_assert_max_num_queries: Any) -> None:
    c.rule("40", basis="collected")
    payer = fin.payer(percent="70")

    def grow(n: int) -> None:
        for _ in range(n):
            c.work("100.00", "50.00", payer=payer)

    def queries() -> int:
        with CaptureQueriesContext(connection) as seen:
            engine.compute(c.doctor, date(2025, 1, 31))
        return len(seen)

    grow(2)
    few = queries()
    grow(8)
    assert queries() == few
    assert few <= 12
    draft = c.draft()
    assert draft.line_count == 20
    with django_assert_max_num_queries(45):
        c.approve(draft)


def test_the_ledger_owes_what_the_statements_say(c: Center) -> None:
    c.rule("35", basis="collected")
    invoice = c.work("333.33")
    c.approved()
    c.credits(invoice, day=FEB)
    c.work("77.77", day=FEB)
    c.approved(FEB)
    total = sum((s.lines_total for s in DoctorStatement.objects.all()), D(0))
    assert shares.payable_balance(c.doctor) == total
    assert ledger.account_balance("DOCTOR_SHARE", doctor=c.doctor) == total
