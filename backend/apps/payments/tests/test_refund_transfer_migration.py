"""Refunds paid before transfers existed keep their row, their guard and their books (ADR 0038)."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.catalog.tests.seeding import restore_reference_data
from apps.core.tests import builders as b
from apps.core.tests.migrating import latest, migrate
from apps.payments import services as pay
from apps.payments.models import Refund
from apps.payments.tests import fin
from apps.payments.tests.test_refund_transfers import books_agree, make_scene

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    yield
    migrate(latest())


def test_refunds_in_every_state_survive() -> None:
    sc = make_scene()
    paid = pay.approve_refund(sc.cash_request("10.00"), actor=sc.supervisor)
    pay.pay_refund(paid, actor=sc.cashier)
    refused = pay.reject_refund(sc.cash_request("10.00"), actor=sc.supervisor, note="no")
    approved = pay.approve_refund(sc.cash_request("20.00"), actor=sc.supervisor)
    requested = sc.cash_request("30.00")
    rows = "SELECT id, number, status, method, shift_id, paid_at FROM payments_refund ORDER BY id"
    before = b.sql(rows)

    migrate(
        [
            ("payments", "0007_money_out"),
            ("ledger", "0009_seed_payable_accounts"),
        ]
    )
    assert b.sql("SELECT to_regclass('payments_refundrecipient')") == [(None,)]
    migrate(latest())

    assert b.sql(rows) == before
    assert [Refund.objects.get(pk=r.pk).status for r in (paid, refused, approved, requested)] == [
        "paid",
        "rejected",
        "approved",
        "requested",
    ]
    b.sql_rejects("UPDATE payments_refund SET amount = 1 WHERE id = %s", [paid.pk], "REFUND_FINAL")
    pay.pay_refund(approved, actor=sc.cashier)  # what waited is paid as before
    assert pay.expected_cash(sc.shift) == Decimal("470.00")
    books_agree()
