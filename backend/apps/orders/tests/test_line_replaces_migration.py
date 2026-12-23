"""``orders.0005`` on a database in use (ADR 0032): a corrected bill's line gets a real link to
the line it replaced, from the note that named it, and nothing else changes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.billing import services as billing
from apps.catalog.tests.seeding import restore_reference_data
from apps.core.tests import builders as b
from apps.orders.models import ServiceLine
from apps.payments.tests import fin

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("orders", "0004_line_guard_void_admission_nights")]


def _migrate(targets: Any) -> None:
    MigrationExecutor(connection).migrate(targets)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    yield
    _migrate(latest)


def test_corrected_lines_are_linked_and_a_typed_note_is_not_trusted() -> None:
    cashier, supervisor = fin.staff("cashier"), fin.staff("cashier_supervisor")
    doctor = fin.staff("doctor")
    v = fin.visit()
    svc = fin.priced("lab", "80.00")
    [line] = fin.order(v, doctor, svc)
    inv = fin.invoice(v, cashier)
    note = billing.create_credit_note(
        inv, [(inv.lines.get(), 1)], actor=cashier, reason="PRICE_ERROR"
    )
    [new] = billing.approve_credit_note(note, actor=supervisor, rebill=True).replacements
    # The same words typed by a person: about a line that was never credited, and nonsense.
    [paid] = fin.order(v, doctor, svc)
    fin.order(v, doctor, svc, note=f"replaces line {paid.pk}")
    fin.order(v, doctor, svc, note="replaces line 99999999999999999999")
    fin.order(v, doctor, svc, note=f"replaces line {line.pk}")
    assert ServiceLine.objects.filter(replaces__isnull=False).count() == 1

    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    events = apps.get_model("orders", "ServiceLineEvent")
    rows = "SELECT id, order_note, billing_status, updated_at FROM orders_serviceline ORDER BY id"
    before, history = b.sql(rows), events.objects.count()
    _migrate(BEFORE)
    columns = b.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'orders_serviceline'"
    )
    assert ("replaces_id",) not in columns
    _migrate(latest)

    assert dict(
        ServiceLine.objects.filter(replaces__isnull=False).values_list("pk", "replaces")
    ) == {new.pk: line.pk}
    assert b.sql(rows) == before
    assert events.objects.count() == history  # the backfill is not an edit
    b.db_rejects(
        lambda: ServiceLine.objects.filter(pk=new.pk).update(replaces=None), "LINE_REPLACES_FIXED"
    )
