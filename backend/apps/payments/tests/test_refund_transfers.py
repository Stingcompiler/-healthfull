"""Refunds paid by bank transfer (FEATURES 6.14, ADR 0038)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from api.errors import PermissionRequired
from apps.billing.models import CreditNote
from apps.core.models import Notification, User
from apps.ledger import services as ledger
from apps.ledger.models import JournalEntry, JournalLine
from apps.ops import integrity
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.patients.models import Patient
from apps.payments import refund_transfers as rt
from apps.payments import services as pay
from apps.payments.models import Bank, MoneyOut, Payment, Refund, RefundRecipient, Shift
from apps.payments.tests import fin
from apps.reports import queries as reports
from apps.reports.kit import Filters
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db
SENDER = "عثمان علي محمد"


@pytest.fixture(autouse=True)
def _seed() -> None:
    fin.seed()


@dataclass
class Scene:
    """A patient whose paid service was cancelled: 70 of confirmed credit to give back."""

    cashier: User
    supervisor: User
    accountant: User
    shift: Shift
    bok: Bank
    patient: Patient
    note: CreditNote
    line: ServiceLine
    payment: Payment

    def to(self, name: str = SENDER, explanation: str = "") -> rt.To:
        return rt.To(name, "بنكك", "٠٩١٢ ٣٤٥ ٦٧٨", explanation)

    def request(self, amount: str = "70.00", **kw: Any) -> Refund:
        return rt.request_transfer(
            self.patient,
            D(amount),
            credit_note=self.note,
            to=kw.pop("to", self.to()),
            actor=self.cashier,
            reason="SERVICE_CANCELLED",
        )

    def approved(self, amount: str = "70.00") -> Refund:
        return pay.approve_refund(self.request(amount), actor=self.supervisor)

    def cash_request(self, amount: str = "70.00") -> Refund:
        return pay.request_refund(
            self.patient,
            D(amount),
            credit_note=self.note,
            actor=self.cashier,
            reason="SERVICE_CANCELLED",
        )

    def complete(self, refund: Refund, reference: str = "OUT-1", **kw: Any) -> Refund:
        return rt.complete_sending(
            refund.pk, bank=self.bok, reference=reference, actor=self.accountant, **kw
        )

    def sent(self, reference: str = "OUT-1", amount: str = "70.00") -> Refund:
        refund = rt.start_sending(self.approved(amount).pk, actor=self.accountant)
        return self.complete(refund, reference)


def make_scene(*, confirmed: bool = True, opening: str = "500.00", sender: str = SENDER) -> Scene:
    cashier, supervisor = fin.staff("cashier"), fin.staff("cashier_supervisor")
    shift = pay.open_shift(cashier, D(opening))
    bok = Bank.objects.get(code="BOK")
    patient = fin.patient(full_name_ar="سارة عمر حسن", full_name_en="Sara Omer Hassan")
    visit = fin.visit(patient)
    (line,) = fin.order(visit, fin.staff("doctor"), fin.priced("lab", "70.00"))
    inv = fin.invoice(visit, cashier)
    payment = pay.record_payment(
        shift,
        patient,
        "bank_transfer",
        D("70.00"),
        actor=cashier,
        bank=bok,
        reference="IN-1",
        sender_name=sender,
        auto=True,
    )
    if confirmed:
        pay.confirm_transfer(payment, actor=supervisor, note="statement")
    orders.cancel_line(line, "SAMPLE_UNUSABLE", supervisor, open_refund=False)
    return Scene(
        cashier=cashier,
        supervisor=supervisor,
        accountant=fin.staff("accountant"),
        shift=shift,
        bok=bok,
        patient=patient,
        note=CreditNote.objects.get(invoice=inv),
        line=line,
        payment=payment,
    )


@pytest.fixture
def sc() -> Scene:
    return make_scene()


def refused(code: str, fn: Any, *args: Any, **kw: Any) -> DomainError:
    with pytest.raises(DomainError) as exc:
        fn(*args, **kw)
    assert exc.value.code == code
    return exc.value


def books_agree() -> None:
    report = integrity.run([n for n in integrity.CHECKS if n != "search_locale"])
    assert report.ok, {r.name: r.problems for r in report.results if not r.ok}


# --- the way of the money --------------------------------------------------------------------


def test_a_refund_is_requested_approved_sent_and_recorded(sc: Scene) -> None:
    sender = fin.staff("accountant")
    refund = sc.request()
    assert (refund.status, refund.method, refund.shift, refund.number[:4]) == (
        "requested",
        "bank_transfer",
        None,
        "RFD-",
    )
    assert refund.recipient.account == "0912345678"
    refused("REFUND_NOT_APPROVED", rt.start_sending, refund.pk, actor=sender)
    pay.approve_refund(refund, actor=sc.supervisor)
    assert Notification.objects.filter(user=sender, kind="refund_to_send").count() == 1
    refused("REFUND_NOT_SENDING", sc.complete, refund)

    bank_before = ledger.account_balance("BANK")
    sending = rt.start_sending(refund.pk, actor=sender)
    assert (sending.status, sending.sending_by) == ("sending", sender)
    assert ledger.account_balance("BANK") == bank_before  # nothing moved yet

    paid = sc.complete(refund, " out-٠٠٧ ", transfer_date=timezone.localdate() - timedelta(days=1))
    assert (paid.status, paid.paid_by, paid.shift, paid.bank, paid.reference) == (
        "paid",
        sc.accountant,
        None,
        None,
        "",
    )
    money = MoneyOut.objects.get(kind="refund", source_id=refund.pk)
    assert paid.money == money
    assert (money.route, money.bank, money.reference_norm, money.amount, money.shift) == (
        "bank",
        sc.bok,
        "OUT007",
        D("70.00"),
        None,
    )
    assert ledger.account_balance("BANK") == bank_before - D("70.00")
    assert pay.credit_balance(sc.patient) == D("0.00")
    books_agree()


def test_no_drawer_and_no_shift_report_ever_shows_it(sc: Scene) -> None:
    before = pay.expected_cash(sc.shift)
    sc.sent()
    assert pay.expected_cash(sc.shift) == before == D("500.00")
    assert ledger.account_balance("CASH", shift=sc.shift) == before
    summary = pay.shift_summary(sc.shift)
    assert (summary.refunds_paid, summary.refunds, summary.movements.cash_refunds) == (
        D("0.00"),
        (),
        D("0.00"),
    )
    entry = JournalEntry.objects.get(source_type="refund")
    assert entry.shift is None
    closed = pay.close_shift(sc.shift, before, actor=sc.cashier)
    assert closed.variance == D("0.00")
    fin.assert_books_balance()


def test_it_needs_no_open_shift(sc: Scene) -> None:
    refund = sc.approved()
    pay.close_shift(sc.shift, D("500.00"), actor=sc.cashier)
    rt.start_sending(refund.pk, actor=sc.accountant)
    assert sc.complete(refund).status == "paid"
    rt.reverse_transfer(refund.pk, reason="account closed", actor=sc.supervisor)
    books_agree()


def test_a_cash_refund_works_as_before(sc: Scene) -> None:
    refund = pay.approve_refund(sc.cash_request(), actor=sc.supervisor)
    assert not Notification.objects.filter(kind="refund_to_send").exists()
    refused("REFUND_METHOD_DIFFERS", rt.start_sending, refund.pk, actor=sc.accountant)
    paid = pay.pay_refund(refund, actor=sc.cashier)
    assert (paid.status, paid.method, paid.shift, paid.money) == ("paid", "cash", sc.shift, None)
    assert pay.expected_cash(sc.shift) == D("430.00")
    refused(
        "REFUND_NOT_REVERSIBLE",
        rt.reverse_transfer,
        refund.pk,
        reason="no",
        actor=sc.supervisor,
    )
    books_agree()


# --- never twice, never too much -------------------------------------------------------------


def test_a_transfer_is_not_paid_from_a_drawer_nor_sent_twice(sc: Scene) -> None:
    refund = sc.approved()
    refused("REFUND_METHOD_DIFFERS", pay.pay_refund, refund, actor=sc.cashier)
    rt.start_sending(refund.pk, actor=sc.accountant)
    refused("REFUND_BEING_SENT", rt.start_sending, refund.pk, actor=sc.supervisor)
    refused("REFUND_BEING_SENT", pay.reject_refund, refund, actor=sc.supervisor, note="no")
    refused("REFUND_BEING_SENT", rt.change_method, refund.pk, to=None, actor=sc.cashier)
    sc.complete(refund)
    refused("REFUND_NOT_SENDING", sc.complete, refund, "OUT-2")
    refused("REFUND_NOT_APPROVED", rt.start_sending, refund.pk, actor=sc.accountant)
    assert MoneyOut.objects.filter(kind="refund").count() == 1


def test_never_more_than_the_credit_note_released(sc: Scene) -> None:
    refused("REFUND_EXCEEDS_SOURCE", sc.request, "70.01")
    sc.request("40.00")
    refused("REFUND_EXCEEDS_SOURCE", sc.cash_request, "30.01")
    sc.cash_request("30.00")
    refused("REFUND_EXCEEDS_SOURCE", sc.request, "0.01")


def test_money_being_sent_cannot_be_spent(sc: Scene) -> None:
    """The transfer may already have left: its credit is promised until it is recorded."""
    refund = sc.approved("50.00")
    assert pay.spendable_credit(sc.patient) == D("70.00")
    rt.start_sending(refund.pk, actor=sc.accountant)
    assert pay.credit_balance(sc.patient) == D("70.00")  # the books: not recorded yet
    assert pay.spendable_credit(sc.patient) == D("20.00")
    assert pay.patient_balance(sc.patient).spendable == D("20.00")  # what the portal shows
    payment = Payment.objects.get(pk=sc.payment.pk)

    def owed(price: str) -> Any:
        visit = fin.visit(sc.patient)
        fin.order(visit, fin.staff("doctor"), fin.priced("lab", price))
        return fin.invoice(visit, sc.cashier)

    too_much, enough = owed("21.00"), owed("20.00")
    refused(
        "ALLOCATION_EXCEEDS_PAYMENT",
        pay.allocate,
        payment,
        [(too_much, D("21.00"))],
        actor=sc.cashier,
    )
    pay.allocate(payment, [(enough, D("20.00"))], actor=sc.cashier)
    sc.complete(refund)
    assert pay.spendable_credit(sc.patient) == pay.credit_balance(sc.patient) == D("0.00")
    books_agree()


def test_credit_spent_since_the_approval_is_not_sent(sc: Scene) -> None:
    refund = sc.approved()
    visit = fin.visit(sc.patient)
    fin.order(visit, fin.staff("doctor"), fin.priced("lab", "10.00"))
    inv = fin.invoice(visit, sc.cashier)
    payment = Payment.objects.get(pk=sc.payment.pk)
    pay.allocate(payment, [(inv, D("10.00"))], actor=sc.cashier)
    refused("REFUND_EXCEEDS_CREDIT", rt.start_sending, refund.pk, actor=sc.accountant)


def test_money_of_an_unconfirmed_transfer_is_never_sent_back() -> None:
    sc = make_scene(confirmed=False)
    refund = sc.request()
    refused("REFUND_EXCEEDS_CREDIT", pay.approve_refund, refund, actor=sc.supervisor)
    pay.confirm_transfer(sc.payment, actor=sc.supervisor, note="statement")
    pay.approve_refund(refund, actor=sc.supervisor)
    # It bounces after the approval: the refund is stopped before the bank is opened.
    pay.reject_transfer(sc.payment, actor=sc.supervisor, reason="NOT_RECEIVED")
    refused("REFUND_EXCEEDS_CREDIT", rt.start_sending, refund.pk, actor=sc.accountant)


def test_what_was_sent_is_recorded_even_if_the_payment_bounced_meanwhile(sc: Scene) -> None:
    refund = sc.approved()
    rt.start_sending(refund.pk, actor=sc.accountant)
    pay.reject_transfer(sc.payment, actor=sc.supervisor, reason="NOT_RECEIVED")
    sc.complete(refund)
    assert pay.credit_balance(sc.patient) == D("-70.00")
    books_agree()


# --- who -------------------------------------------------------------------------------------


def test_each_step_has_its_permission(sc: Scene) -> None:
    refund = sc.request()
    doctor = fin.staff("doctor")
    for fn in (
        lambda: rt.start_sending(refund.pk, actor=sc.cashier),
        lambda: rt.release_sending(refund.pk, note="x", actor=sc.cashier),
        lambda: rt.complete_sending(refund.pk, bank=sc.bok, reference="1", actor=sc.cashier),
        lambda: rt.reverse_transfer(refund.pk, reason="x", actor=sc.cashier),
        lambda: rt.change_method(refund.pk, to=None, actor=doctor),
        lambda: rt.request_transfer(
            sc.patient, D("1"), credit_note=sc.note, to=sc.to(), actor=doctor, reason="ORDER_ERROR"
        ),
    ):
        with pytest.raises(PermissionRequired):
            fn()


def test_nobody_approves_the_account_they_typed(sc: Scene) -> None:
    refund = rt.request_transfer(
        sc.patient,
        D("70.00"),
        credit_note=sc.note,
        to=sc.to(),
        actor=sc.supervisor,
        reason="SERVICE_CANCELLED",
    )
    refused("SELF_APPROVAL_NOT_ALLOWED", pay.approve_refund, refund, actor=sc.supervisor)


# --- the recipient ---------------------------------------------------------------------------


def test_money_goes_back_to_whoever_sent_it(sc: Scene) -> None:
    assert sc.request("10.00", to=sc.to("عثمان على محمد احمد")).recipient.differs is False
    error = refused("REFUND_RECIPIENT_DIFFERS", sc.request, "10.00", to=sc.to("سارة عمر"))
    assert error.details == {"compared_with": "sender"}
    assert not Refund.objects.filter(recipient__isnull=True).exists()  # nothing half made
    other = sc.request("10.00", to=sc.to("سارة عمر", "  هي  المريضة نفسها "))
    assert (other.recipient.differs, other.recipient.differs_note) == (True, "هي المريضة نفسها")


def test_without_a_known_sender_the_patients_own_name_counts() -> None:
    sc = make_scene(sender="")
    assert sc.request("10.00", to=sc.to("ساره عمر")).recipient.differs is False
    assert sc.request("10.00", to=sc.to("SARA HASSAN")).recipient.differs is False
    error = refused("REFUND_RECIPIENT_DIFFERS", sc.request, "10.00", to=sc.to(SENDER))
    assert error.details == {"compared_with": "patient"}


def test_a_recipient_never_reaches_a_message_or_a_history_row(sc: Scene, caplog: Any) -> None:
    from django.db import connection

    refund = sc.sent()
    rt.reverse_transfer(refund.pk, reason="wrong number", actor=sc.supervisor)
    error = refused(
        "REFUND_RECIPIENT_INVALID",
        sc.request,
        to=rt.To("Secret Person", "Bankak", "x" * 41),
    )
    secrets = ("0912345678", SENDER, "Secret Person")
    assert "Secret" not in f"{error} {error.details} {sc.to()!r}"
    assert not any(s in caplog.text for s in secrets)
    assert not any(s in str(n.payload) for s in secrets for n in Notification.objects.all())
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_jsonb(e)::text FROM payments_refundevent e")
        events = " ".join(r[0] for r in cursor.fetchall())
        cursor.execute("SELECT metadata::text FROM pghistory_context")
        events += " ".join(r[0] for r in cursor.fetchall())
    assert events
    assert not any(s in events for s in secrets)
    assert SENDER not in MoneyOut.objects.get(refund=refund).payee


# --- changing the way, giving up, coming back ------------------------------------------------


def test_a_cash_refund_the_drawer_cannot_pay_becomes_a_transfer() -> None:
    sc = make_scene(opening="0.00")
    cash = pay.approve_refund(sc.cash_request(), actor=sc.supervisor)
    refused("CASH_INSUFFICIENT", pay.pay_refund, cash, actor=sc.cashier)
    refused("REFUND_METHOD_DIFFERS", rt.change_method, cash.pk, to=None, actor=sc.cashier)
    new = rt.change_method(cash.pk, to=sc.to(), actor=sc.cashier)
    cash.refresh_from_db()
    assert (cash.status, cash.decision_note) == ("rejected", rt.METHOD_CHANGED)
    assert (new.status, new.method, new.amount, new.reason_code) == (
        "requested",  # nobody approved this account yet
        "bank_transfer",
        cash.amount,
        cash.reason_code,
    )
    assert cash.number in new.reason_note
    refused("REFUND_NOT_APPROVED", pay.pay_refund, cash, actor=sc.cashier)
    back = rt.change_method(new.pk, to=None, actor=sc.cashier)
    assert (back.method, back.status) == ("cash", "requested")
    assert not RefundRecipient.objects.filter(refund=back).exists()
    refused("REFUND_NOT_REQUESTED", rt.change_method, new.pk, to=None, actor=sc.cashier)


def test_a_wrong_recipient_leaves_the_old_request_alone(sc: Scene) -> None:
    cash = pay.approve_refund(sc.cash_request(), actor=sc.supervisor)
    refused(
        "REFUND_RECIPIENT_DIFFERS",
        rt.change_method,
        cash.pk,
        to=sc.to("هدى صالح"),
        actor=sc.cashier,
    )
    cash.refresh_from_db()
    assert cash.status == "approved"


def test_a_transfer_that_was_not_made_waits_again(sc: Scene) -> None:
    refund = sc.approved()
    rt.start_sending(refund.pk, actor=sc.accountant)
    refused("REASON_REQUIRED", rt.release_sending, refund.pk, note=" ", actor=sc.accountant)
    released = rt.release_sending(refund.pk, note="the app is down", actor=sc.supervisor)
    assert (released.status, released.sending_by, released.sending_at) == ("approved", None, None)
    assert pay.spendable_credit(sc.patient) == D("70.00")
    refused("REFUND_NOT_SENDING", rt.release_sending, refund.pk, note="x", actor=sc.accountant)
    pay.reject_refund(refund, actor=sc.supervisor, note="patient keeps it")


def test_a_returned_transfer_is_undone_today_and_can_be_refunded_again(sc: Scene) -> None:
    refund = sc.sent()
    refused("REFUND_EXCEEDS_SOURCE", sc.cash_request, "0.01")
    bank = ledger.account_balance("BANK")
    refused("REASON_REQUIRED", rt.reverse_transfer, refund.pk, reason=" ", actor=sc.supervisor)
    rt.reverse_transfer(refund.pk, reason="account closed", actor=sc.supervisor)
    refund.refresh_from_db()
    assert refund.status == "paid"  # the document stays what it was
    assert (refund.reversal.reason, refund.reversal.approved_by) == (
        "account closed",
        sc.supervisor,
    )
    assert refund.reversal.money.amount == D("-70.00")
    assert ledger.account_balance("BANK") == bank + D("70.00")
    assert pay.credit_balance(sc.patient) == pay.spendable_credit(sc.patient) == D("70.00")
    refused("REFUND_REVERSED", rt.reverse_transfer, refund.pk, reason="x", actor=sc.supervisor)
    books_agree()

    again = pay.approve_refund(sc.request(), actor=sc.supervisor)
    rt.start_sending(again.pk, actor=sc.accountant)
    assert sc.complete(again, "OUT-1").status == "paid"  # the bank may resend under one reference
    refused("REFUND_EXCEEDS_SOURCE", sc.cash_request, "0.01")
    books_agree()


# --- the bank's side -------------------------------------------------------------------------


def test_the_bank_details_are_checked_and_a_reference_is_used_once(sc: Scene) -> None:
    sc.sent("OUT-1", "30.00")
    refund = rt.start_sending(sc.approved("40.00").pk, actor=sc.accountant)
    refused("PAYOUT_REFERENCE_USED", sc.complete, refund, "out 1")
    refused("REFERENCE_REQUIRED", sc.complete, refund, "  ")
    tomorrow = timezone.localdate() + timedelta(days=1)
    refused("TRANSFER_DATE_FUTURE", sc.complete, refund, "OUT-2", transfer_date=tomorrow)
    refused(
        "BANK_REQUIRED",
        rt.complete_sending,
        refund.pk,
        bank=None,
        reference="OUT-2",
        actor=sc.accountant,
    )
    refund.refresh_from_db()
    assert refund.status == "sending"
    assert sc.complete(refund, "IN-1").status == "paid"  # money in has its own references
    books_agree()


# --- reports ---------------------------------------------------------------------------------


def _row(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    (row,) = (r for r in rows if r["method"]["en"] == method)
    return row


def test_daily_reports_say_how_a_refund_was_paid(sc: Scene) -> None:
    today = Filters(timezone.localdate(), timezone.localdate())
    refund = sc.approved("30.00")
    (alert,) = (a for a in reports.dashboard().alerts if a.key == "refunds_to_send")
    assert (alert.count, alert.amount) == (1, D("30.00"))
    rt.start_sending(refund.pk, actor=sc.accountant)
    assert any(a.key == "refunds_to_send" for a in reports.dashboard().alerts)
    sc.complete(refund)
    assert not any(a.key == "refunds_to_send" for a in reports.dashboard().alerts)
    pay.pay_refund(
        pay.approve_refund(sc.cash_request("40.00"), actor=sc.supervisor), actor=sc.cashier
    )
    report = reports.adjustments(today)
    rows = report.section("refunds").rows
    assert _row(rows, "Bank transfer")["amount"] == D("30.00")
    assert _row(rows, "Cash")["amount"] == D("40.00")
    assert report.metric("refunds") == D("70.00")
    rt.reverse_transfer(refund.pk, reason="account closed", actor=sc.supervisor)
    report = reports.adjustments(today)
    returned = _row(report.section("refunds").rows, "Transfer returned by the bank")
    assert returned["amount"] == D("-30.00")
    assert report.metric("refunds") == D("40.00")
    details = [r for r in report.section("detail").rows if r["document"] == refund.number]
    assert {r["amount"] for r in details} == {D("-30.00"), D("30.00")}


def test_the_integrity_check_sees_a_refund_whose_money_and_ledger_differ(sc: Scene) -> None:
    refund = sc.sent()
    assert integrity.run(["refunds"]).ok
    from domain import ledger as dl

    ledger.post(
        dl.post_refund_transfer(refund.pk, sc.patient.pk, D("5"), reversal=True),
        actor=sc.accountant,
    )
    (result,) = integrity.run(["refunds"]).results
    assert (result.ok, result.count) == (False, 1)
    assert not JournalLine.objects.filter(entry__source_type="refund", shift__isnull=False).exists()


def test_doctor_shares_follow_the_credit_note_not_how_its_money_went_back() -> None:
    from apps.doctor_shares.tests.scene import FEB, Center, at

    c = Center()
    c.rule("40")
    invoice = c.work("1000.00")
    c.approved()
    note = c.credits(invoice, day=FEB)

    def share() -> tuple[Decimal, Decimal]:
        with at(FEB, 15):
            draft = c.draft(FEB)
            return draft.lines_total, draft.net

    before = share()
    assert before[0] == D("-400.00")
    refund = rt.request_transfer(
        invoice.patient,
        D("1000.00"),
        credit_note=note,
        to=rt.To("Any Name", "Any Bank", "12345", "test"),
        actor=c.admin,
        reason="SERVICE_CANCELLED",
    )
    pay.approve_refund(refund, actor=c.accountant)
    rt.start_sending(refund.pk, actor=c.accountant)
    rt.complete_sending(
        refund.pk, bank=Bank.objects.get(code="BOK"), reference="S-1", actor=c.accountant
    )
    assert share() == before
    rt.reverse_transfer(refund.pk, reason="back", actor=c.accountant)
    assert share() == before
