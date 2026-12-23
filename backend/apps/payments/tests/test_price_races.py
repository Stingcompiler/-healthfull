"""An approval and a price change effective now never interleave (ADR 0031, invariant 6).

Each on its own connection, one of them held before its commit: the other waits, and reads
its moment only afterwards. So the prices an invoice froze are always those of the version in
effect at its approval, whichever came first.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import Invoice
from apps.catalog import services as catalog
from apps.catalog.models import PriceListVersion
from apps.catalog.tests.seeding import restore_reference_data
from apps.payments.tests import fin
from apps.payments.tests.test_review_races import Held, Other
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seed() -> None:
    restore_reference_data()
    fin.seed()


def _setup() -> tuple[Any, Invoice, Any, Any]:
    cashier, manager = fin.staff("cashier"), fin.staff("manager")
    svc = fin.priced("lab", "100.00")
    v = fin.visit()
    fin.order(v, fin.staff("doctor"), svc)
    return svc, billing.create_draft_invoice(v, cashier), cashier, manager


def _derive(svc: Any, manager: Any) -> PriceListVersion:
    return catalog.derive_version(
        fin.cash_list(), start_now=True, reason="rate", actor=manager, changes={svc.pk: D("150")}
    )


def _bulk(_svc: Any, manager: Any) -> PriceListVersion:
    return catalog.bulk_percentage_update(
        fin.cash_list(), percent=50, start_now=True, reason="rate", actor=manager
    )


def _raw(_svc: Any, manager: Any) -> PriceListVersion:
    """Written around the services: the guard trigger takes the same lock."""
    now = timezone.now()
    return PriceListVersion.objects.create(
        price_list=fin.cash_list(),
        effective_from=timezone.localdate(now),
        starts_at=now,
        start_reason="raw",
        started_by=manager,
    )


Change = Callable[[Any, Any], PriceListVersion]


@pytest.mark.parametrize("change", [_derive, _bulk])
def test_a_change_now_waits_for_an_approval_and_starts_after_it(change: Change) -> None:
    svc, draft, cashier, manager = _setup()
    held = Held(lambda: billing.approve_invoice(draft, actor=cashier)).start()
    other = Other(lambda: change(svc, manager)).start()
    assert not other.finished_within(1.0), "the version did not wait for the approval"
    inv = held.commit()
    assert isinstance(inv, Invoice), inv
    assert other.finished_within(30)
    version = other.result
    assert isinstance(version, PriceListVersion), version
    assert inv.patient_total == D("100.00")
    assert version.starts_at > fin.some(inv.approved_at)
    assert catalog.effective_version(fin.cash_list(), fin.some(inv.approved_at)) == (
        inv.lines.get().price_list_version
    )
    fin.assert_books_balance()


@pytest.mark.parametrize("change", [_derive, _bulk])
def test_an_approval_waits_for_a_change_now_and_uses_its_prices(change: Change) -> None:
    svc, draft, cashier, manager = _setup()
    held = Held(lambda: change(svc, manager)).start()
    other = Other(lambda: billing.approve_invoice(draft, actor=cashier)).start()
    assert not other.finished_within(1.0), "the approval did not wait for the version"
    version = held.commit()
    assert isinstance(version, PriceListVersion), version
    assert other.finished_within(30)
    inv = other.result
    assert isinstance(inv, Invoice), inv
    assert inv.patient_total == D("150.00")
    assert inv.lines.get().price_list_version == version
    assert version.starts_at < fin.some(inv.approved_at)
    fin.assert_books_balance()


def test_an_approval_that_waited_still_refuses_the_total_nobody_saw() -> None:
    svc, draft, cashier, manager = _setup()
    held = Held(lambda: _derive(svc, manager)).start()
    other = Other(
        lambda: billing.approve_invoice(draft, actor=cashier, seen_total=D("100.00"))
    ).start()
    assert not other.finished_within(1.0)
    held.commit()
    assert other.finished_within(30)
    assert isinstance(other.result, DomainError), other.result
    assert other.result.code == "INVOICE_TOTAL_CHANGED"
    draft.refresh_from_db()
    assert (draft.status, draft.number) == ("draft", None)


def test_a_version_written_around_the_services_waits_too() -> None:
    svc, draft, cashier, manager = _setup()
    held = Held(lambda: billing.approve_invoice(draft, actor=cashier)).start()
    other = Other(lambda: _raw(svc, manager)).start()
    assert not other.finished_within(1.0), "the raw insert did not wait for the approval"
    assert isinstance(held.commit(), Invoice)
    assert other.finished_within(30)
    assert isinstance(other.result, PriceListVersion), other.result
    inv = Invoice.objects.get(pk=draft.pk)
    assert other.result.starts_at > fin.some(inv.approved_at)


def test_a_planned_version_started_now_waits_for_an_approval() -> None:
    svc, draft, cashier, manager = _setup()
    planned = catalog.derive_version(
        fin.cash_list(),
        effective_from=timezone.localdate() + timedelta(days=4),
        actor=manager,
        changes={svc.pk: D("150")},
    )
    held = Held(lambda: billing.approve_invoice(draft, actor=cashier)).start()
    other = Other(lambda: catalog.start_version_now(planned, actor=manager, reason="rate")).start()
    assert not other.finished_within(1.0)
    inv = held.commit()
    assert other.finished_within(30)
    assert inv.patient_total == D("100.00")
    assert other.result.starts_at > inv.approved_at
