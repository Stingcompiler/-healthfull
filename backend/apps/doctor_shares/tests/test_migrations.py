"""``ledger.0006``/``0007`` and ``doctor_shares.0001`` on a database in use (ADR 0035)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from django.db import transaction

from apps.catalog.tests.seeding import restore_reference_data
from apps.core.tests import builders as b
from apps.core.tests.migrating import latest, migrate
from apps.payments.tests import fin

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seed() -> Iterator[None]:
    restore_reference_data()
    fin.seed()
    yield
    migrate(latest())


def test_the_books_of_a_center_are_untouched() -> None:
    visit = fin.visit()
    fin.order(visit, fin.staff("doctor"), fin.priced("procedure", "100.00"))
    invoice = fin.invoice(visit, fin.staff("cashier"))
    lines = (
        "SELECT l.id, a.code, l.debit, l.credit, l.invoice_id, l.service_kind"
        " FROM ledger_journalline l JOIN ledger_account a ON a.id = l.account_id ORDER BY l.id"
    )
    codes = "SELECT code, sort_order FROM ledger_account ORDER BY sort_order"
    before, chart = b.sql(lines), b.sql(codes)
    assert before
    assert {"DOCTOR_SHARE", "DOCTOR_PAYABLE"} <= {code for code, _ in chart}

    migrate([("doctor_shares", None), ("ledger", "0005_seed_cash_safe")])  # type: ignore[list-item]
    assert b.sql("SELECT to_regclass('doctor_shares_sharerule')") == [(None,)]
    with transaction.atomic():  # the chart as it was: its own guard forbids this
        b.sql("SET LOCAL session_replication_role = replica")
        b.sql("DELETE FROM ledger_account WHERE code IN ('DOCTOR_SHARE', 'DOCTOR_PAYABLE')")
    migrate(latest())

    assert b.sql(lines) == before
    assert b.sql(codes) == chart
    assert b.sql("SELECT count(*) FROM ledger_journalline WHERE doctor_id IS NOT NULL") == [(0,)]
    assert b.sql("SELECT count(*) FROM doctor_shares_sharerule") == [(0,)]
    assert fin.ar_patient(invoice.patient, invoice) == invoice.patient_total
