"""Two people paying back the same money at once, on separate connections (ADR 0038)."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from apps.catalog.tests.seeding import restore_reference_data
from apps.payments import refund_transfers as rt
from apps.payments import services as pay
from apps.payments.models import MoneyOut, Payment, Refund
from apps.payments.tests import fin
from apps.payments.tests.test_refund_transfers import books_agree, make_scene
from apps.payments.tests.test_review_races import Held, Other, _code

D = Decimal
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seed() -> None:
    restore_reference_data()
    fin.seed()


def race(first: Callable[[], Any], second: Callable[[], Any]) -> tuple[str, str]:
    """``first`` holds its commit while ``second`` runs: the second must wait for it."""
    held = Held(first).start()
    other = Other(second).start()
    assert not other.finished_within(1.0), other.result
    result = held.commit()
    assert other.finished_within(60)
    return _code(result), _code(other.result)


def test_cash_and_transfer_requests_never_share_the_same_money() -> None:
    sc = make_scene()
    assert race(sc.cash_request, sc.request) == ("ok", "REFUND_EXCEEDS_SOURCE")
    assert Refund.objects.count() == 1


def test_one_refund_is_paid_in_cash_or_replaced_by_a_transfer() -> None:
    sc = make_scene()
    refund = pay.approve_refund(sc.cash_request(), actor=sc.supervisor)
    assert race(
        lambda: pay.pay_refund(refund, actor=sc.cashier),
        lambda: rt.change_method(refund.pk, to=sc.to(), actor=sc.cashier),
    ) == ("ok", "REFUND_NOT_REQUESTED")
    books_agree()


def test_two_people_never_send_the_same_refund() -> None:
    sc = make_scene()
    refund = sc.approved()

    def start(actor: Any) -> Callable[[], Any]:
        return lambda: rt.start_sending(refund.pk, actor=actor)

    assert race(start(sc.accountant), start(sc.supervisor)) == ("ok", "REFUND_BEING_SENT")
    refund.refresh_from_db()
    assert refund.sending_by == sc.accountant


def test_a_transfer_is_recorded_and_returned_once() -> None:
    sc = make_scene()
    refund = rt.start_sending(sc.approved().pk, actor=sc.accountant)
    assert race(lambda: sc.complete(refund, "OUT-1"), lambda: sc.complete(refund, "OUT-2")) == (
        "ok",
        "REFUND_NOT_SENDING",
    )

    def back() -> Any:
        return rt.reverse_transfer(refund.pk, reason="returned", actor=sc.supervisor)

    assert race(back, back) == ("ok", "REFUND_REVERSED")
    assert MoneyOut.objects.count() == 2
    books_agree()


def test_credit_is_sent_back_or_spent_never_both() -> None:
    sc = make_scene()
    refund = sc.approved()
    visit = fin.visit(sc.patient)
    fin.order(visit, fin.staff("doctor"), fin.priced("lab", "70.00"))
    inv = fin.invoice(visit, sc.cashier)
    payment = Payment.objects.get(pk=sc.payment.pk)

    def spend() -> Any:
        return pay.allocate(payment, [(inv, D("70.00"))], actor=sc.cashier)

    outcome = race(lambda: rt.start_sending(refund.pk, actor=sc.accountant), spend)
    assert outcome[0] == "ok"
    assert outcome[1] == "ALLOCATION_EXCEEDS_PAYMENT"
    books_agree()
