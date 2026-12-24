"""The migrations of ADR 0037 on a database in use: stock, moves and the policy stay as they
were, nothing is on hold afterwards, and a hold works at once."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.catalog.tests.seeding import restore_reference_data
from apps.core.models import Policy, ReasonCode
from apps.core.tests import builders as b
from apps.core.tests.migrating import latest, migrate
from apps.payments.tests import fin
from apps.pharmacy import holds
from apps.pharmacy.models import BatchHold, TemperaturePoint
from apps.pharmacy.tests.test_services import expiry, stock

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [
    ("core", "0026_supplier_return_reason"),
    ("pharmacy", "0009_supplier_returns"),
]


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    yield
    migrate(latest())


def test_a_center_in_use_keeps_its_stock_and_its_policy() -> None:
    item, store = b.item(), b.store("PHX")
    near = stock(item, store, 30, expiry(40), "NEAR")
    b.stock_move(near, store, "-4", kind="dispense")
    policy = Policy.load()
    policy.claims_second_approver = False
    policy.save()
    kept = {
        sql: b.sql(sql)
        for sql in (
            "SELECT id, batch_id, store_id, kind, qty_base FROM pharmacy_stockmove ORDER BY id",
            "SELECT batch_id, store_id, qty_base FROM pharmacy_stockbalance ORDER BY batch_id",
            "SELECT id, code, kind, allows_dispense FROM pharmacy_store ORDER BY id",
            "SELECT id, claims_second_approver, session_idle_minutes FROM core_policy",
        )
    }

    migrate(BEFORE)
    assert b.sql("SELECT to_regclass('pharmacy_batchhold')::text") == [(None,)]
    # Without the rule, as the older version ran.
    b.stock_move(near, store, "-1", kind="dispense")
    migrate(latest())

    moves, balances, *rest = kept
    assert b.sql(moves)[:-1] == kept[moves]
    assert b.sql(balances) == [(near.pk, store.pk, 25)]
    for sql in rest:
        assert b.sql(sql) == kept[sql]
    assert Policy.load().hold_release_second_person is True
    assert not BatchHold.objects.exists()
    assert not TemperaturePoint.objects.exists()
    assert ReasonCode.objects.filter(category="batch_hold", active=True).count() == 5

    holds.place_hold(batch=near, store=None, actor=fin.staff("pharmacist"), reason_code="RECALLED")
    b.db_rejects(lambda: b.stock_move(near, store, "-1", kind="dispense"), match="BATCH_ON_HOLD")
