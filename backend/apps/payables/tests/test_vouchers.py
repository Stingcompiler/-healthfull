"""Money paid out: who asks, who approves, where it comes from, and taking it back."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db.models import Sum
from django.utils import timezone

from api.errors import PermissionRequired
from apps.core import services as core
from apps.core.models import DoctorProfile, Notification
from apps.core.tests import builders as b
from apps.ledger import services as ledger
from apps.ledger.models import JournalLine
from apps.payables import accounts, vouchers
from apps.payables.models import PaymentVoucher, SupplierEntry, VoucherReversal
from apps.payables.tests.scene import Books, books_agree
from apps.payables.tests.test_accounts import refused
from apps.payments import money_out
from apps.payments import services as pay
from apps.payments.models import MoneyOut

D = Decimal
pytestmark = pytest.mark.django_db


@pytest.fixture
def c() -> Books:
    return Books()


def posted(voucher: PaymentVoucher, source: str = "voucher") -> dict[str, Decimal]:
    rows = JournalLine.objects.filter(entry__source_type=source, entry__source_id=voucher.pk)
    totals = rows.values("account__code").annotate(d=Sum("debit"), c=Sum("credit"))
    return {r["account__code"]: r["d"] - r["c"] for r in totals}


# --- approval ------------------------------------------------------------------------------


def test_an_accountants_voucher_waits_for_a_manager(c: Books) -> None:
    voucher = c.expense(actor=c.accountant)
    assert voucher.status == "requested"
    assert voucher.number.startswith("PV-")
    told = Notification.objects.filter(kind="voucher_waiting")
    assert {c.manager.pk, c.admin.pk} <= set(told.values_list("user_id", flat=True))
    assert c.cashier.pk not in told.values_list("user_id", flat=True)
    with pytest.raises(PermissionRequired):
        vouchers.approve(voucher.pk, actor=c.accountant)
    refused("VOUCHER_NOT_APPROVED", c.pays, voucher)
    vouchers.approve(voucher.pk, actor=c.manager)
    refused("VOUCHER_NOT_REQUESTED", vouchers.approve, voucher.pk, actor=c.admin)
    paid = c.pays(voucher)
    assert (paid.status, paid.decided_by, paid.requested_by) == ("paid", c.manager, c.accountant)
    assert posted(voucher) == {"EXPENSE": D("100.00"), "CASH_SAFE": D("-100.00")}
    refused("VOUCHER_NOT_APPROVED", c.pays, voucher)
    books_agree()


def test_who_may_approve_needs_nobody_else_until_the_center_sets_a_limit(c: Books) -> None:
    assert c.expense("999999.00").decided_by == c.manager
    core.update_policy(c.admin, voucher_second_approval_above=D("500.00"))
    assert c.expense("500.00").status == "approved"
    above = c.expense("500.01")
    assert above.status == "requested"
    refused("VOUCHER_SECOND_APPROVER", vouchers.approve, above.pk, actor=c.manager)
    b.db_rejects(
        lambda: PaymentVoucher.objects.filter(pk=above.pk).update(
            status="approved", decided_by=c.manager, decided_at=timezone.now()
        ),
        "VOUCHER_SECOND_APPROVER",
    )
    assert vouchers.approve(above.pk, actor=c.admin).decided_by == c.admin


def test_a_request_is_refused_with_a_reason_or_taken_back(c: Books) -> None:
    voucher = c.expense(actor=c.accountant)
    refused("REASON_REQUIRED", vouchers.reject, voucher.pk, note=" ", actor=c.manager)
    with pytest.raises(PermissionRequired):
        vouchers.reject(voucher.pk, note="no", actor=c.cashier)
    assert vouchers.reject(voucher.pk, note="typed twice", actor=c.accountant).status == "rejected"
    refused("VOUCHER_NOT_REQUESTED", vouchers.approve, voucher.pk, actor=c.manager)
    approved = c.expense()
    vouchers.reject(approved.pk, note="not needed", actor=c.admin)
    refused("VOUCHER_NOT_APPROVED", c.pays, approved)


def test_what_an_expense_needs(c: Books) -> None:
    refused("PAYEE_REQUIRED", c.expense, payee=" ")
    refused("DESCRIPTION_REQUIRED", c.expense, description="")
    refused("INVALID_AMOUNT", c.expense, "0.00")
    c.rent.active = False
    c.rent.save()
    refused("CATEGORY_INACTIVE", c.expense)


# --- the drawer ----------------------------------------------------------------------------


def test_a_cashier_asks_for_drawer_money_only(c: Books) -> None:
    for route in ("safe", "bank"):
        with pytest.raises(PermissionRequired):
            c.expense(route=route, actor=c.cashier)
    with pytest.raises(PermissionRequired):
        c.owes("10.00", route="drawer", actor=c.cashier)
    voucher = c.expense("40.00", "drawer", actor=c.cashier)
    assert voucher.status == "requested"
    at_desk = c.expense("30.00", "drawer", actor=c.cashier, approver=c.manager)
    assert (at_desk.status, at_desk.decided_by) == ("approved", c.manager)
    refused("APPROVER_NOT_PERMITTED", c.expense, "1.00", actor=c.manager, approver=c.accountant)


def test_drawer_money_leaves_the_payers_own_open_shift(c: Books) -> None:
    voucher = c.expense("400.00", "drawer")
    refused("SHIFT_NOT_OPEN", c.pays, voucher)
    shift = c.shift(cash="1000.00")
    with pytest.raises(PermissionRequired):
        c.pays(voucher, actor=c.accountant)
    refused("VOUCHER_ROUTE_DIFFERS", c.pays, voucher, source=money_out.From("safe"))
    c.pays(voucher)
    assert pay.expected_cash(shift) == D("600.00")
    assert posted(voucher) == {"EXPENSE": D("400.00"), "CASH": D("-400.00")}
    refused("CASH_INSUFFICIENT", c.pays, c.expense("600.01", "drawer"))
    second = c.pays(c.expense("600.00", "drawer"))
    assert pay.expected_cash(shift) == 0
    books_agree()

    vouchers.reverse(second.pk, reason="wrong amount", route="drawer", actor=c.manager)
    assert pay.expected_cash(shift) == D("600.00")
    summary = pay.shift_summary(shift)
    assert (summary.movements.paid_out, summary.movements.paid_back) == (D("1000.00"), D("600.00"))
    assert [(p.document, p.amount) for p in summary.paid_out] == [
        (voucher.number, D("400.00")),
        (second.number, D("600.00")),
        (second.number, D("-600.00")),
    ]
    pay.close_shift(shift, actor=c.cashier, counted=D("600.00"))
    shift.refresh_from_db()
    frozen = pay.shift_summary(shift)
    assert frozen.frozen
    assert frozen.paid_out == summary.paid_out
    books_agree()


def test_money_of_a_closed_shift_comes_back_to_an_open_one_or_the_safe(c: Books) -> None:
    first = c.shift(cash="500.00")
    one, two, three = (c.pays(c.expense("100.00", "drawer")) for _ in range(3))
    pay.close_shift(first, actor=c.cashier, counted=D("200.00"))
    refused("SHIFT_NOT_OPEN", vouchers.reverse, one.pk, reason="x", route="drawer", actor=c.manager)
    vouchers.reverse(one.pk, reason="paid twice", route="safe", actor=c.manager)
    refused(
        "PAYOUT_RETURN_ROUTE", vouchers.reverse, two.pk, reason="x", route="bank", actor=c.manager
    )
    own = c.shift(c.admin, cash="0.00")
    vouchers.reverse(two.pk, reason="paid twice", route="drawer", actor=c.admin)
    assert pay.expected_cash(own) == D("100.00")
    back = MoneyOut.objects.filter(amount__lt=0).order_by("id")
    assert [(m.route, m.shift_id, m.reversal_of) for m in back] == [
        ("safe", None, one.money),
        ("drawer", own.pk, two.money),
    ]
    three.refresh_from_db()
    assert not three.reversed
    assert ledger.account_balance("EXPENSE", category=c.rent) == D("100.00")
    b.db_rejects(
        lambda: MoneyOut.objects.create(
            kind="voucher",
            source_id=999,
            document="x",
            payee="x",
            route="drawer",
            shift=first,
            amount=D(1),
            moved_by=c.admin,
        ),
        "SHIFT_NOT_OPEN",
    )
    books_agree()


# --- the bank ------------------------------------------------------------------------------


def test_a_bank_reference_pays_once(c: Books) -> None:
    source = c.bank_from("FT-12 3")
    paid = c.pays(c.expense("50.00", "bank"), source=source)
    assert posted(paid) == {"EXPENSE": D("50.00"), "BANK": D("-50.00")}
    second = c.expense("50.00", "bank")
    refused("PAYOUT_REFERENCE_USED", c.pays, second, source=c.bank_from("ft123"))
    refused("REFERENCE_REQUIRED", c.pays, second, source=money_out.From("bank", c.bank, " - "))
    refused("BANK_REQUIRED", c.pays, second, source=money_out.From("bank", None, "A1"))
    tomorrow = timezone.localdate() + timedelta(days=1)
    refused(
        "TRANSFER_DATE_FUTURE",
        c.pays,
        second,
        source=money_out.From("bank", c.bank, "A1", tomorrow),
    )
    vouchers.reverse(paid.pk, reason="wrong voucher", route="bank", actor=c.manager)
    c.pays(second, source=c.bank_from("FT123"))  # the transfer was real: it belongs here
    assert ledger.account_balance("BANK") == D("-50.00")
    c.bank.active = False
    c.bank.save()
    refused("BANK_INACTIVE", c.pays, c.expense("1.00", "bank"))
    books_agree()


# --- suppliers -----------------------------------------------------------------------------


def test_one_payment_covers_several_receipts_in_part(c: Books) -> None:
    today = timezone.localdate()
    old = c.receive("10.00", invoiced=today - timedelta(days=40))  # 100
    new = c.receive("20.00")  # 200
    c.pays(c.owes("150.00"))
    assert (c.debt(old).open_amount, c.debt(new).open_amount) == (D("0.00"), D("150.00"))
    c.pays(c.owes("50.00", bills=[(c.debt(new), "50.00")], route="bank"))
    assert c.debt(new).open_amount == D("100.00")
    assert c.balance() == D("100.00")
    assert ledger.account_balance("EXPENSE") == 0  # paying a debt is not an expense
    books_agree()


def test_waiting_vouchers_never_promise_a_debt_twice(c: Books) -> None:
    entry = c.debt(c.receive("10.00"))
    first = c.owes("70.00", actor=c.accountant)
    refused("SUPPLIER_ADVANCE_CONFIRM", c.owes, "40.00")
    refused("SUPPLIER_DEBT_OVERPAID", c.owes, "40.00", bills=[(entry, "40.00")])
    c.owes("30.00", bills=[(entry, "30.00")])
    vouchers.reject(first.pk, note="cancelled", actor=c.manager)
    c.owes("70.00", bills=[(entry, "70.00")])


def test_an_advance_settles_the_next_receipt(c: Books) -> None:
    c.pays(c.owes("250.00", allow_advance=True))
    assert c.balance() == D("-250.00")
    first = c.receive("10.00")
    second = c.receive("20.00")
    assert (c.debt(first).open_amount, c.debt(second).open_amount) == (0, D("50.00"))
    refused("SUPPLIER_NOTHING_TO_MATCH", accounts.use_advance, c.supplier, actor=c.accountant)
    books_agree()


def test_an_advance_waits_for_debts_already_promised(c: Books) -> None:
    receipt = c.receive("10.00")
    waiting = c.owes("100.00", actor=c.accountant)
    c.pays(c.owes("60.00", allow_advance=True))
    assert c.debt(receipt).open_amount == D("100.00")
    vouchers.reject(waiting.pk, note="use the advance", actor=c.manager)
    assert accounts.use_advance(c.supplier, actor=c.accountant) == 1
    assert c.debt(receipt).open_amount == D("40.00")


def test_a_debt_that_shrank_is_not_paid_as_it_was(c: Books) -> None:
    receipt = c.receive("10.00")
    voucher = c.owes("100.00")
    c.send_back(receipt, 4)
    refused("SUPPLIER_DEBT_OVERPAID", c.pays, voucher)
    voucher.refresh_from_db()
    assert (voucher.status, MoneyOut.objects.count()) == ("approved", 0)
    vouchers.reject(voucher.pk, note="goods went back", actor=c.manager)
    c.pays(c.owes("60.00"))
    assert c.balance() == 0
    books_agree()


def test_reversing_a_payment_opens_its_debts_again(c: Books) -> None:
    first, second = c.receive("10.00"), c.receive("20.00")
    paid = c.pays(c.owes("350.00", allow_advance=True))
    assert c.balance() == D("-50.00")
    refused("REASON_REQUIRED", vouchers.reverse, paid.pk, reason="", route="safe", actor=c.manager)
    with pytest.raises(PermissionRequired):
        vouchers.reverse(paid.pk, reason="x", route="safe", actor=c.accountant)
    done = vouchers.reverse(paid.pk, reason="cheque returned", route="safe", actor=c.manager)
    assert done.reversed
    assert (c.debt(first).open_amount, c.debt(second).open_amount) == (D("100.00"), D("200.00"))
    assert accounts.open_credits(c.supplier) == []
    assert [i.open for i in accounts.open_debts(c.supplier)] == [D("100.00"), D("200.00")]
    assert c.balance() == D("300.00")
    refused(
        "VOUCHER_REVERSED", vouchers.reverse, paid.pk, reason="x", route="safe", actor=c.manager
    )
    c.pays(c.owes("300.00"))
    assert c.balance() == 0
    books_agree()


def test_cash_on_delivery_is_one_step_at_the_receipt_and_one_at_the_drawer(c: Books) -> None:
    receipt = c.receive("10.00", pay_on_delivery=True, invoice_no="INV-9")
    voucher = PaymentVoucher.objects.get()
    assert (voucher.route, voucher.amount, voucher.status) == ("drawer", D("100.00"), "requested")
    assert voucher.requested_by == c.pharmacist
    assert receipt.number in voucher.description
    vouchers.approve(voucher.pk, actor=c.manager)
    c.shift()
    c.pays(voucher)
    assert c.debt(receipt).open_amount == 0
    assert c.balance() == 0
    # An advance pays first; nothing is asked for what it covers.
    c.pays(c.owes("130.00", allow_advance=True))
    c.receive("10.00", pay_on_delivery=True)
    assert PaymentVoucher.objects.filter(route="drawer").count() == 1
    c.receive("10.00", pay_on_delivery=True)
    assert PaymentVoucher.objects.filter(route="drawer").latest("id").amount == D("70.00")
    books_agree()


# --- the database's own guards -------------------------------------------------------------


def test_paid_vouchers_and_money_are_frozen(c: Books) -> None:
    waiting = c.expense(actor=c.accountant)
    rows = PaymentVoucher.objects.filter(pk=waiting.pk)
    b.db_rejects(lambda: rows.update(amount=D(1)), "Cannot update")
    b.db_rejects(lambda: rows.update(status="paid"), "VOUCHER_TRANSITION")
    b.db_rejects(lambda: rows.delete(), "VOUCHER_FINAL")
    paid = c.pays(c.expense("20.00"))
    rows = PaymentVoucher.objects.filter(pk=paid.pk)
    b.db_rejects(lambda: rows.update(reversed=True), "VOUCHER_FINAL")
    b.db_rejects(lambda: rows.update(decision_note="x"), "VOUCHER_FINAL")
    b.db_rejects(lambda: rows.update(status="rejected"), "VOUCHER_FINAL")
    money = MoneyOut.objects.filter(voucher=paid)
    b.db_rejects(lambda: money.update(amount=D(1)), "MONEY_OUT_PERMANENT")
    b.db_rejects(lambda: money.update(reversed=True), "MONEY_OUT_PERMANENT")
    b.sql_rejects(
        "DELETE FROM payments_moneyout WHERE id = %s", [paid.money_id], "MONEY_OUT_PERMANENT"
    )
    common = {"kind": "voucher", "document": "x", "payee": "x", "moved_by": c.admin}
    b.db_rejects(
        lambda: MoneyOut.objects.create(
            source_id=paid.pk, route="safe", amount=D(-19), reversal_of=paid.money, **common
        ),
        "MONEY_OUT_REVERSAL_INVALID",
    )
    other = MoneyOut.objects.create(source_id=77, route="safe", amount=D(20), **common)
    approved = c.expense("20.00")
    b.db_rejects(
        lambda: PaymentVoucher.objects.filter(pk=approved.pk).update(status="paid", money=other),
        "VOUCHER_MONEY",
    )
    b.db_rejects(
        lambda: VoucherReversal.objects.create(
            voucher=paid, reason="x", approved_by=c.admin, money=other
        ),
        "VOUCHER_MONEY",
    )
    assert not SupplierEntry.objects.exists()


# --- doctors -------------------------------------------------------------------------------


def test_nobody_decides_on_a_payment_to_themselves(c: Books) -> None:
    from apps.doctor_shares.tests.scene import Center

    center = Center()
    user = center.doctor.user
    from apps.core.models import Role, UserRole

    UserRole.objects.create(user=user, role=Role.objects.get(code="manager"))
    center.rule("40")
    center.work("1000.00")
    statement = center.approved()
    assert DoctorProfile.objects.get(user=user) == statement.doctor

    def ask(amount: str, actor: Any = user) -> PaymentVoucher:
        return vouchers.request_doctor(
            statement=statement, amount=D(amount), route="safe", actor=actor
        )

    voucher = ask("150.00")
    assert voucher.status == "requested"
    refused("VOUCHER_OWN_PAYOUT", vouchers.approve, voucher.pk, actor=user)
    b.db_rejects(
        lambda: PaymentVoucher.objects.filter(pk=voucher.pk).update(
            status="approved", decided_by=user, decided_at=timezone.now()
        ),
        "VOUCHER_OWN_PAYOUT",
    )
    vouchers.approve(voucher.pk, actor=c.manager)
    c.pays(voucher)
    refused(
        "VOUCHER_OWN_PAYOUT", vouchers.reverse, voucher.pk, reason="x", route="safe", actor=user
    )
    assert ledger.account_balance("DOCTOR_PAYABLE", doctor=statement.doctor) == D("250.00")
    refused("DOCTOR_STATEMENT_OVERPAID", ask, "250.01", c.manager)
    c.pays(ask("250.00", c.manager))
    refused("DOCTOR_STATEMENT_OVERPAID", ask, "0.01", c.manager)
    vouchers.reverse(voucher.pk, reason="wrong doctor", route="safe", actor=c.manager)
    assert vouchers.statement_taken(statement) == D("250.00")
    c.pays(ask("150.00", c.manager))
    assert ledger.account_balance("DOCTOR_PAYABLE", doctor=statement.doctor) == 0
    b.db_rejects(
        lambda: PaymentVoucher.objects.create(
            number="PV-X",
            kind="doctor",
            statement=statement,
            amount=D("1.00"),
            route="safe",
            payee="x",
            description="x",
            requested_by=c.admin,
        ),
        "DOCTOR_STATEMENT_OVERPAID",
    )
    books_agree()


def test_only_an_approved_statement_is_paid(c: Books) -> None:
    from apps.doctor_shares.tests.scene import Center

    center = Center()
    center.rule("40")
    center.work("1000.00")
    draft = center.draft()
    refused(
        "DOCTOR_STATEMENT_NOT_APPROVED",
        vouchers.request_doctor,
        statement=draft,
        amount=D("1.00"),
        route="safe",
        actor=c.manager,
    )
