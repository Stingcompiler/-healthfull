"""``orders.0006`` on a database in use (ADR 0033): lines paid by a transfer nobody confirmed
are marked, exactly as the services mark them, and nothing else changes."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.billing import services as billing
from apps.catalog.tests.seeding import restore_reference_data
from apps.core.models import Policy
from apps.core.tests import builders as b
from apps.ops import integrity
from apps.orders import services as orders
from apps.orders.models import ServiceLine
from apps.payments import services as pay
from apps.payments.models import Bank
from apps.payments.tests import fin

D = Decimal
pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("orders", "0005_line_replaces")]


def _migrate(targets: Any) -> None:
    MigrationExecutor(connection).migrate(targets)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    yield
    _migrate(latest)


def test_lines_paid_by_unconfirmed_money_are_marked_and_nothing_else_changes() -> None:
    cashier, supervisor = fin.staff("cashier"), fin.staff("cashier_supervisor")
    doctor, nurse = fin.staff("doctor"), fin.staff("nurse")
    Policy.load()
    Policy.objects.update(allow_partial_payment=True)
    shift = pay.open_shift(cashier, D("0.00"))
    bank = Bank.objects.get(code="BOK")
    insurer = fin.payer(percent="60")

    def bill(*prices: str, **visit: Any) -> tuple[list[ServiceLine], Any]:
        v = fin.visit(**visit)
        lines = fin.order(v, doctor, *(fin.priced("procedure", p) for p in prices))
        return lines, fin.invoice(v, cashier)

    def take(inv: Any, method: str, amount: str) -> Any:
        extra: dict[str, Any] = (
            {} if method == "cash" else {"bank": bank, "reference": f"FT{b.n()}"}
        )
        return pay.record_payment(
            shift,
            inv.patient,
            method,
            D(amount),
            actor=cashier,
            allocations=[(inv, D(amount))],
            **extra,
        )

    [forged], inv = bill("80.00")
    take(inv, "bank_transfer", "80.00")
    [_, second, unpaid], inv = bill("50.00", "50.00", "50.00")
    take(inv, "qr", "40.00")
    take(inv, "cash", "60.00")
    [insured], inv = bill("100.00", payer_obj=insurer)
    take(inv, "card", "40.00")
    [cash_line], inv = bill("30.00")
    take(inv, "cash", "30.00")
    [confirmed], inv = bill("30.00")
    pay.confirm_transfer(take(inv, "bank_transfer", "30.00"), actor=supervisor, note="seen")
    [rejected], inv = bill("30.00")
    pay.reject_transfer(
        take(inv, "bank_transfer", "30.00"), actor=supervisor, reason="NOT_RECEIVED"
    )
    [done], inv = bill("20.00")
    take(inv, "bank_transfer", "20.00")
    orders.perform_procedure(done, nurse)
    # A credited first line leaves its confirmed money to the second one.
    [credited, kept], inv = bill("50.00", "50.00")
    take(inv, "cash", "50.00")
    take(inv, "bank_transfer", "50.00")
    note = billing.create_credit_note(
        inv, [(inv.lines.order_by("line_no")[0], 1)], actor=cashier, reason="PRICE_ERROR"
    )
    billing.approve_credit_note(note, actor=supervisor)

    marked = set(ServiceLine.objects.filter(unconfirmed_money=True).values_list("pk", flat=True))
    assert {forged.pk, second.pk, insured.pk, done.pk} <= marked
    assert not marked & {unpaid.pk, cash_line.pk, confirmed.pk, rejected.pk, credited.pk}

    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    events = apps.get_model("orders", "ServiceLineEvent")
    rows = "SELECT id, billing_status, fulfilment_status, updated_at FROM orders_serviceline"
    before, history = sorted(b.sql(rows)), events.objects.count()
    _migrate(BEFORE)
    _migrate(latest)

    assert (
        set(ServiceLine.objects.filter(unconfirmed_money=True).values_list("pk", flat=True))
        == marked
    )
    assert integrity.run(["unconfirmed_money"]).ok
    assert (kept.pk in marked) == ServiceLine.objects.get(pk=kept.pk).unconfirmed_money
    assert sorted(b.sql(rows)) == before
    assert events.objects.count() == history  # the backfill is not an edit
    assert Policy.load().confirmed_money_kinds == []  # off: nobody waits
    assert not orders.awaiting_confirmation().exists()
