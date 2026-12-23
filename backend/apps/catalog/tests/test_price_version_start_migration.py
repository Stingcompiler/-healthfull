"""``catalog.0005`` on a database in use (ADR 0031): a day becomes its first moment in
Khartoum, and no version, price, history row or approved invoice changes its meaning."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.billing.models import Invoice
from apps.catalog import services as catalog
from apps.catalog.models import PriceItem, PriceListVersion
from apps.catalog.tests.seeding import restore_reference_data
from apps.core.tests import builders as b
from apps.payments.tests import fin

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("catalog", "0004_public_site_content")]


def _migrate(targets: list[tuple[str, str]]) -> None:
    MigrationExecutor(connection).migrate(targets)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    latest = [
        n for n in MigrationExecutor(connection).loader.graph.leaf_nodes() if n[0] == "catalog"
    ]
    yield
    _migrate(latest)


def test_existing_versions_and_invoices_keep_their_meaning() -> None:
    today = timezone.localdate()
    manager, cashier = fin.staff("manager"), fin.staff("cashier")
    svc = fin.priced("lab", "100.00")
    v = fin.visit()
    fin.order(v, fin.staff("doctor"), svc)
    inv = fin.invoice(v, cashier)
    planned = catalog.derive_version(
        fin.cash_list(),
        effective_from=today + timedelta(days=30),
        actor=manager,
        changes={svc.pk: Decimal("120.00")},
    )
    events = apps.get_model("catalog", "PriceListVersionEvent")
    versions = "SELECT id, price_list_id, effective_from, note FROM catalog_pricelistversion"
    prices = "SELECT id, version_id, service_id, unit_price FROM catalog_priceitem"
    rows = {sql: b.sql(f"{sql} ORDER BY id") for sql in (versions, prices)}
    history = events.objects.count()
    line = inv.lines.get()

    latest: Any = [
        n for n in MigrationExecutor(connection).loader.graph.leaf_nodes() if n[0] == "catalog"
    ]
    _migrate(BEFORE)
    columns = b.sql(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'catalog_pricelistversion'"
    )
    assert ("starts_at",) not in columns
    _migrate(latest)

    for sql, before in rows.items():
        assert b.sql(f"{sql} ORDER BY id") == before
    assert events.objects.count() == history  # the backfill is not an edit
    assert not events.objects.filter(starts_at__isnull=True).exists()
    for version in PriceListVersion.objects.all():
        local = timezone.localtime(version.starts_at)
        assert (local.date(), local.hour, local.minute) == (version.effective_from, 0, 0)
        assert (version.start_reason, version.started_by) == ("", None)
    # Every approval still resolves to the version its lines froze, and a planned one waits.
    invoice = Invoice.objects.get(pk=inv.pk)
    at = fin.some(invoice.approved_at)
    assert catalog.effective_version(fin.cash_list(), at).pk == line.price_list_version_id
    assert catalog.effective_version(fin.cash_list(), timezone.now()).pk != planned.pk
    # The history is append-only again, and the guards are back and still protect the frozen line.
    b.db_rejects(
        lambda: PriceItem.objects.filter(service=svc, version=line.price_list_version_id).update(
            unit_price=Decimal("1.00")
        ),
        "PRICE_VERSION_LOCKED",
    )
    b.db_rejects(lambda: events.objects.update(note="rewritten"), "Cannot update or delete")
    b.db_rejects(
        lambda: PriceListVersion.objects.create(price_list=fin.cash_list(), effective_from=today),
        "PRICE_VERSION_BACKDATED",
    )
