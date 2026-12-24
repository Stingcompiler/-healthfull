"""Two people at once, on separate connections (the pattern of ``payments/test_review_races``)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.catalog.tests.seeding import restore_reference_data
from apps.payables import accounts, vouchers
from apps.payables.models import PaymentVoucher, SupplierEntry
from apps.payables.tests.scene import Books, books_agree
from apps.payments import money_out
from apps.payments import services as pay
from apps.payments.models import MoneyOut
from apps.payments.tests.test_review_races import Held, Other, _code
from apps.pharmacy import services as ps

D = Decimal
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def c() -> Books:
    restore_reference_data()
    return Books()


def _second_waits(held: Held, other: Other) -> str:
    assert not other.finished_within(1), "the second did not wait"
    assert _code(held.commit()) == "ok"
    other.thread.join(30)
    return _code(other.result)


def test_a_voucher_pressed_twice_is_paid_once(c: Books) -> None:
    shift = c.shift(cash="500.00")
    voucher = c.expense("300.00", "drawer")
    held = Held(lambda: c.pays(voucher)).start()
    other = Other(lambda: c.pays(voucher)).start()
    assert _second_waits(held, other) in {"CASH_INSUFFICIENT", "VOUCHER_NOT_APPROVED"}
    assert MoneyOut.objects.count() == 1
    assert pay.expected_cash(shift) == D("200.00")
    books_agree()


def test_two_people_never_ask_for_the_same_debt_twice(c: Books) -> None:
    entry = c.debt(c.receive("10.00"))
    held = Held(lambda: c.owes("80.00", bills=[(entry, "80.00")])).start()
    other = Other(lambda: c.owes("80.00", bills=[(entry, "80.00")], actor=c.admin)).start()
    assert _second_waits(held, other) == "SUPPLIER_DEBT_OVERPAID"
    assert PaymentVoucher.objects.count() == 1


def test_a_payment_and_a_return_of_one_receipt_follow_each_other(c: Books) -> None:
    receipt = c.receive("10.00")
    voucher = c.owes("100.00")
    asked = ps.request_return(
        receipt,
        lines=[(receipt.lines.get().batch_id or 0, 5)],
        actor=c.pharmacist,
        note="",
    )
    held = Held(lambda: ps.approve_adjustment(asked, actor=c.manager)).start()
    other = Other(lambda: c.pays(voucher)).start()
    assert _second_waits(held, other) == "SUPPLIER_DEBT_OVERPAID"
    assert c.balance() == D("50.00")
    assert MoneyOut.objects.count() == 0
    books_agree()


def test_one_transfer_reference_pays_one_voucher(c: Books) -> None:
    one, two = c.expense("10.00", "bank"), c.expense("10.00", "bank")
    source = money_out.From("bank", c.bank, "TR-1")
    held = Held(lambda: c.pays(one, source=source)).start()
    other = Other(lambda: c.pays(two, source=source)).start()
    assert _second_waits(held, other) == "PAYOUT_REFERENCE_USED"


def test_a_payout_never_lands_in_a_shift_that_is_closing(c: Books) -> None:
    shift = c.shift(cash="500.00")
    voucher = c.expense("300.00", "drawer")
    held = Held(lambda: pay.close_shift(shift, actor=c.cashier, counted=D("500.00"))).start()
    other = Other(lambda: c.pays(voucher)).start()
    assert _second_waits(held, other) in {"SHIFT_CLOSED", "SHIFT_NOT_OPEN"}
    assert MoneyOut.objects.count() == 0
    books_agree()


def test_two_reversals_bring_the_money_back_once(c: Books) -> None:
    paid = c.pays(c.expense("50.00"))

    def back(actor: object) -> PaymentVoucher:
        return vouchers.reverse(paid.pk, reason="twice", route="safe", actor=actor)  # type: ignore[arg-type]

    held = Held(lambda: back(c.manager)).start()
    other = Other(lambda: back(c.admin)).start()
    assert _second_waits(held, other) == "VOUCHER_REVERSED"
    assert MoneyOut.objects.filter(amount__lt=0).count() == 1


def test_no_receipt_slips_past_the_start_of_the_accounts() -> None:
    restore_reference_data()
    c = Books(start=False)
    draft = c.draft("10.00")
    held = Held(lambda: accounts.start_accounts(actor=c.manager)).start()
    other = Other(lambda: ps.post_receipt(draft, actor=c.pharmacist)).start()
    assert _second_waits(held, other) == "ok"
    assert SupplierEntry.objects.get().receipt == draft
    assert timezone.localdate() == SupplierEntry.objects.get().dated
    books_agree()


def test_two_people_never_enter_one_opening_balance_twice(c: Books) -> None:
    def opening() -> SupplierEntry:
        return accounts.add_opening(
            c.supplier, D("10.00"), dated=timezone.localdate(), note="", actor=c.accountant
        )

    held = Held(opening).start()
    other = Other(opening).start()
    assert _second_waits(held, other) == "OPENING_DUPLICATE"
