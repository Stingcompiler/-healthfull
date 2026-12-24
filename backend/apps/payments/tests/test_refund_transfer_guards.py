"""What the database refuses for refunds by transfer, to the application's own role (ADR 0038)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.core.tests import builders as b
from apps.payments import refund_transfers as rt
from apps.payments import services as pay
from apps.payments.models import MoneyOut
from apps.payments.tests import fin
from apps.payments.tests.test_refund_transfers import Scene, make_scene

pytestmark = pytest.mark.django_db
STATUS = "UPDATE payments_refund SET status = %s WHERE id = %s"


@pytest.fixture
def sc() -> Scene:
    fin.seed()
    return make_scene()


def test_steps_are_not_skipped(sc: Scene) -> None:
    transfer = sc.approved("30.00")
    cash = pay.approve_refund(sc.cash_request("40.00"), actor=sc.supervisor)
    with b.as_app_role():
        b.sql_rejects(STATUS, ["paid", transfer.pk], "REFUND_TRANSITION")
        b.sql_rejects(STATUS, ["sending", cash.pk], "REFUND_TRANSITION")
        b.sql_rejects(STATUS, ["sending", transfer.pk], "payments_refund_sending_documented")
        b.sql_rejects(
            "UPDATE payments_refund SET method = 'cash' WHERE id = %s", [transfer.pk], "Cannot"
        )
    rt.start_sending(transfer.pk, actor=sc.accountant)
    with b.as_app_role():
        b.sql_rejects(STATUS, ["rejected", transfer.pk], "REFUND_TRANSITION")
        b.sql_rejects(
            "UPDATE payments_refund SET decided_by_id = %s WHERE id = %s",
            [sc.accountant.pk, transfer.pk],
            "REFUND_DECISION_FINAL",
        )
        b.sql_rejects(
            "UPDATE payments_refund SET status = 'paid', paid_by_id = %s, paid_at = now()"
            " WHERE id = %s",
            [sc.accountant.pk, transfer.pk],
            "payments_refund_route",
        )


def test_a_transfer_is_paid_only_with_its_own_money(sc: Scene) -> None:
    first = sc.sent("OUT-1", "30.00")
    second = rt.start_sending(sc.approved("40.00").pk, actor=sc.accountant)
    pays = (
        "UPDATE payments_refund SET status = 'paid', paid_by_id = %s, paid_at = now(),"
        " money_id = %s WHERE id = %s"
    )
    with b.as_app_role():
        b.sql_rejects(pays, [sc.accountant.pk, first.money_id, second.pk], "REFUND_MONEY")
        b.sql_rejects(
            "UPDATE payments_refund SET status = 'paid', shift_id = %s, paid_by_id = %s,"
            " paid_at = now() WHERE id = %s",
            [sc.shift.pk, sc.accountant.pk, second.pk],
            "payments_refund_route",
        )


def test_an_unnamed_account_is_not_approved(sc: Scene) -> None:
    b.sql(
        "INSERT INTO payments_refund (number, patient_id, amount, method, reference,"
        " credit_note_id, reason_code_id, reason_note, status, requested_by_id, requested_at,"
        " decision_note) VALUES ('RFD-X', %s, 10, 'bank_transfer', '', %s, %s, '', 'requested',"
        " %s, now(), '')",
        [sc.patient.pk, sc.note.pk, b.reason("refund").pk, sc.cashier.pk],
    )
    with b.as_app_role():
        b.sql_rejects(
            "UPDATE payments_refund SET status = 'approved', decided_by_id = %s,"
            " decided_at = now() WHERE number = 'RFD-X'",
            [sc.supervisor.pk],
            "REFUND_RECIPIENT_REQUIRED",
        )


def test_a_paid_transfer_its_recipient_and_its_return_never_change(sc: Scene) -> None:
    refund = sc.sent()
    rt.reverse_transfer(refund.pk, reason="returned", actor=sc.supervisor)
    with b.as_app_role():
        b.sql_rejects(STATUS, ["sending", refund.pk], "REFUND_FINAL")
        b.sql_rejects(
            "UPDATE payments_refund SET money_id = NULL WHERE id = %s", [refund.pk], "REFUND_FINAL"
        )
        for statement in (
            "UPDATE payments_refundrecipient SET account = 'x'",
            "UPDATE payments_refundreversal SET reason = 'x'",
            "DELETE FROM payments_refundrecipient",
            "DELETE FROM payments_refundreversal",
        ):
            b.sql_rejects(statement, (), "APPEND_ONLY")


def test_a_return_needs_the_money_that_undoes_it(sc: Scene) -> None:
    refund = sc.sent()
    with b.as_app_role():
        b.sql_rejects(
            "INSERT INTO payments_refundreversal (refund_id, reason, approved_by_id,"
            " approved_at, money_id) VALUES (%s, 'x', %s, now(), %s)",
            [refund.pk, sc.supervisor.pk, refund.money_id],
            "REFUND_MONEY",
        )
    assert MoneyOut.objects.get(refund=refund).amount == Decimal("70.00")
