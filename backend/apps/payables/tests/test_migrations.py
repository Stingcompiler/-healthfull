"""The payables migrations on a database in use: receipts already posted make no debt, the
books and the frozen shift reports stay as they were (ADR 0036)."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.db import transaction

from apps.catalog.tests.seeding import restore_reference_data
from apps.core.models import Policy
from apps.core.tests import builders as b
from apps.core.tests.migrating import latest, migrate
from apps.payables.categories import EXPENSE_CATEGORIES
from apps.payables.models import ExpenseCategory
from apps.payables.tests.scene import Books, books_agree
from apps.payments import services as pay
from apps.payments.tests import fin

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    yield
    migrate(latest())


def test_a_center_in_use_is_untouched() -> None:
    c = Books(start=False)
    receipt = c.receive("50.00")
    shift = c.shift(cash="100.00")
    pay.close_shift(shift, actor=c.cashier, counted=Decimal("100.00"))
    lines = "SELECT id, account_id, debit, credit FROM ledger_journalline ORDER BY id"
    codes = "SELECT code, sort_order FROM ledger_account ORDER BY sort_order"
    before, chart = b.sql(lines), b.sql(codes)

    migrate(
        [
            ("payables", None),  # type: ignore[list-item]
            ("ledger", "0007_seed_doctor_accounts"),
            ("payments", "0006_bank_statements"),
            ("pharmacy", "0008_dispense_needs_confirmed_money"),
            ("core", "0024_confirmed_money_policy"),
        ]
    )
    assert b.sql("SELECT to_regclass('payables_supplierentry')") == [(None,)]
    assert not {"SUPPLIER_PAYABLE", "EXPENSE"} & {code for code, _ in b.sql(codes)}
    with transaction.atomic():  # a report frozen before vouchers existed says nothing of them
        b.sql("SET LOCAL session_replication_role = replica")
        b.sql(
            "UPDATE payments_shift SET close_report = jsonb_set(close_report #- '{paid_out}',"
            " '{movements}', (close_report->'movements') - 'paid_out' - 'paid_back')"
            " WHERE id = %s",
            [shift.pk],
        )
    migrate(latest())

    assert b.sql(lines) == before
    assert b.sql(codes) == chart
    assert b.sql("SELECT count(*) FROM payables_supplierentry") == [(0,)]
    assert b.sql("SELECT count(*) FROM payables_supplieraccountsstart") == [(0,)]
    assert Policy.load().voucher_second_approval_above is None
    receipt.refresh_from_db()
    assert (receipt.status, receipt.total_cost) == ("posted", Decimal("500.00"))
    shift.refresh_from_db()
    summary = pay.shift_summary(shift)
    assert summary.frozen
    assert (summary.paid_out, summary.movements.paid_out) == ((), Decimal(0))
    seeded = ExpenseCategory.objects.order_by("id").values_list("code", "name_ar", "name_en")
    assert tuple(seeded) == EXPENSE_CATEGORIES
    books_agree()


def test_the_seeded_categories_match_the_list() -> None:
    seed = importlib.import_module("apps.payables.migrations.0002_seed_expense_categories")
    assert tuple(seed.EXPENSE_CATEGORIES) == EXPENSE_CATEGORIES
