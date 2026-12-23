"""Prices that change now (ADR 0031): invariant 6 with a moment instead of a day.

An approval prices from the version in effect at that moment; a version started at once needs
a reason, is recorded, and never reaches an invoice approved before it; and nobody is charged
a total the cashier did not see.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import Invoice, InvoiceLine
from apps.catalog import services as catalog
from apps.catalog.models import PriceItem, PriceList, PriceListVersion
from apps.core.db import CENTER_TIME_ZONE
from apps.core.tests import builders as b
from apps.payments.tests import api_kit as kit
from apps.payments.tests import fin
from apps.payments.tests.api_kit import Desk, error, ok
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _seed() -> None:
    fin.seed()


@pytest.fixture
def d(make_user: Any) -> Desk:
    return kit.desk(make_user)


def _draft(price: str = "100.00", payer: Any = None) -> tuple[Any, Invoice, Any]:
    cashier = fin.staff("cashier")
    svc = fin.priced("lab", price)
    v = fin.visit(payer_obj=payer)
    fin.order(v, fin.staff("doctor"), svc)
    return svc, billing.create_draft_invoice(v, cashier), cashier


def _reprice_now(svc: Any, price: str, actor: Any = None, plist: Any = None) -> PriceListVersion:
    return catalog.derive_version(
        plist or fin.cash_list(),
        start_now=True,
        reason="the pound fell",
        actor=actor or fin.staff("manager"),
        changes={svc.pk: D(price)},
    )


def _code(exc: pytest.ExceptionInfo[DomainError]) -> str:
    return exc.value.code


# --- a version that starts now ----------------------------------------------------------------


def test_the_database_day_is_the_centers_day() -> None:
    """The guards and the migration turn a day into a moment in SQL, in this zone."""
    assert settings.TIME_ZONE == CENTER_TIME_ZONE


def test_approved_before_keeps_its_price_approved_after_gets_the_new_one() -> None:
    svc, draft, cashier = _draft("100.00")
    before = billing.approve_invoice(draft, actor=cashier)
    new = _reprice_now(svc, "150.00")
    v = fin.visit()
    fin.order(v, fin.staff("doctor"), svc)
    after = fin.invoice(v, cashier)

    assert (before.patient_total, after.patient_total) == (D("100.00"), D("150.00"))
    assert after.lines.get().price_list_version == new
    assert before.lines.get().price_list_version != new
    assert fin.some(before.approved_at) < new.starts_at < fin.some(after.approved_at)
    assert before.priced_on == after.priced_on == timezone.localdate()
    # Read again later, both still resolve to the version they froze.
    for inv in (before, after):
        at = fin.some(inv.approved_at)
        assert catalog.effective_version(fin.cash_list(), at) == inv.lines.get().price_list_version
    fin.assert_books_balance()


def test_several_versions_start_on_one_day_each_with_its_reason_and_author() -> None:
    svc, *_ = _draft("100.00")
    manager = fin.staff("manager")
    versions = [_reprice_now(svc, price, manager) for price in ("110.00", "121.00", "133.00")]
    assert len({v.starts_at for v in versions}) == 3
    assert {v.effective_from for v in versions} == {timezone.localdate()}
    assert [v.based_on_id for v in versions[1:]] == [v.pk for v in versions[:2]]
    for v in versions:
        assert (v.start_reason, v.started_by) == ("the pound fell", manager)
        assert v.starts_at <= timezone.now()
    assert catalog.effective_version(fin.cash_list(), timezone.now()) == versions[-1]
    event = apps.get_model("catalog", "PriceListVersionEvent").objects.get(
        pgh_obj_id=versions[0].pk
    )
    assert event.pgh_context.metadata == {
        "user": manager.pk,
        "reason": "price change effective now: the pound fell",
    }
    assert event.start_reason == "the pound fell"


def test_starting_now_needs_a_reason_prices_and_a_clear_choice() -> None:
    svc, *_ = _draft()
    manager = fin.staff("manager")
    count = PriceListVersion.objects.count()

    def make(**extra: Any) -> None:
        catalog.create_version(
            fin.cash_list(), **{"prices": {svc.pk: D("1.00")}, "actor": manager, **extra}
        )

    tomorrow = timezone.localdate() + timedelta(days=1)
    for extra, code in (
        ({"start_now": True}, "REASON_REQUIRED"),
        ({"start_now": True, "reason": "  "}, "REASON_REQUIRED"),
        ({"start_now": True, "reason": "x", "prices": {}}, "PRICE_VERSION_EMPTY"),
        ({}, "PRICE_VERSION_START_REQUIRED"),
        ({"start_now": True, "effective_from": tomorrow}, "PRICE_VERSION_START_REQUIRED"),
        ({"effective_from": tomorrow - timedelta(days=1)}, "PRICE_VERSION_BACKDATED"),
    ):
        with pytest.raises(DomainError) as exc:
            make(**extra)
        assert _code(exc) == code, extra
    assert PriceListVersion.objects.count() == count


def test_a_planned_version_can_be_started_now_and_is_then_read_only() -> None:
    svc, draft, cashier = _draft("100.00")
    manager = fin.staff("manager")
    planned = catalog.derive_version(
        fin.cash_list(),
        effective_from=timezone.localdate() + timedelta(days=9),
        actor=manager,
        changes={svc.pk: D("170.00")},
    )
    with pytest.raises(DomainError) as exc:
        catalog.start_version_now(planned, actor=manager, reason=" ")
    assert _code(exc) == "REASON_REQUIRED"
    started = catalog.start_version_now(planned, actor=manager, reason="supplier price rose")
    assert started.pk == planned.pk
    assert started.effective_from == timezone.localdate()
    assert (started.start_reason, started.started_by) == ("supplier price rose", manager)
    assert billing.approve_invoice(draft, actor=cashier).patient_total == D("170.00")
    for again in (
        lambda: catalog.start_version_now(planned, actor=manager, reason="again"),
        lambda: catalog.set_prices(planned, {svc.pk: D("1.00")}, actor=manager),
    ):
        with pytest.raises(DomainError) as exc:
            again()
        assert _code(exc) == "PRICE_VERSION_LOCKED"


def test_a_version_planned_for_a_day_still_takes_over_on_that_day() -> None:
    svc, *_ = _draft("100.00")
    day = timezone.localdate() + timedelta(days=2)
    planned = catalog.derive_version(
        fin.cash_list(), effective_from=day, actor=fin.staff("manager"), changes={}
    )
    now_version = _reprice_now(svc, "150.00")
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.get_current_timezone())
    assert planned.starts_at == midnight
    before = catalog.effective_version(fin.cash_list(), midnight - timedelta(microseconds=1))
    assert before == now_version
    assert catalog.effective_version(fin.cash_list(), midnight) == planned


# --- the bulk percentage, now -----------------------------------------------------------------


def test_bulk_update_now_is_applied_once_to_the_previewed_version(make_user: Any) -> None:
    svc, *_ = _draft("100.00")
    api = kit.actor(make_user, "pricer", "admin").api
    base = f"/api/catalog/price-lists/{fin.cash_list().pk}"
    preview = ok(api.post(f"{base}/bulk-preview", {"percent": "10", "start_now": True}))
    assert preview["start_now"] is True
    assert preview["effective_from"] == timezone.localdate().isoformat()
    body = {
        "percent": "10",
        "start_now": True,
        "reason": "exchange rate",
        "base_version_id": preview["base_version"]["id"],
    }
    error(api.post(f"{base}/bulk-update", {**body, "reason": ""}), 409, "REASON_REQUIRED")
    error(
        api.post(f"{base}/bulk-update", {**body, "base_version_id": None}),
        409,
        "PRICE_BASE_CHANGED",
    )
    done = ok(api.post(f"{base}/bulk-update", body), 201)
    assert (done["status"], done["editable"], done["started_at_once"]) == ("current", False, True)
    assert (done["start_reason"], done["started_by"]) == ("exchange rate", "pricer")
    # The request repeated (a double click, a retry after a lost answer) must not compound.
    error(api.post(f"{base}/bulk-update", body), 409, "PRICE_BASE_CHANGED")
    current = catalog.effective_version(fin.cash_list(), timezone.now())
    assert current.pk == done["id"]
    assert catalog.version_prices(current)[svc.pk] == D("110.00")


def test_api_starts_a_version_now(d: Desk, make_user: Any) -> None:
    svc, *_ = _draft("100.00")
    admin = kit.actor(make_user, "boss", "admin")
    planned = catalog.derive_version(
        fin.cash_list(),
        effective_from=timezone.localdate() + timedelta(days=3),
        actor=admin.user,
        changes={svc.pk: D("140.00")},
    )
    url = f"/api/catalog/versions/{planned.pk}/start-now"
    error(d.cashier.api.post(url, {"reason": "x"}), 403, "PERMISSION_DENIED")
    error(admin.api.post(url, {"reason": "   "}), 409, "REASON_REQUIRED")
    body = ok(admin.api.post(url, {"reason": "exchange rate"}))
    assert (body["status"], body["started_at_once"], body["started_by"]) == (
        "current",
        True,
        "boss",
    )
    error(admin.api.post(url, {"reason": "again"}), 409, "PRICE_VERSION_LOCKED")
    # A new version now, by the API; a start time in the body is not a field and is ignored.
    listed = f"/api/catalog/price-lists/{fin.cash_list().pk}/versions"
    past = "2020-01-01T00:00:00Z"
    made = ok(
        admin.api.post(listed, {"start_now": True, "reason": "again", "starts_at": past}), 201
    )
    assert made["starts_at"] > body["starts_at"] > past
    error(admin.api.post(listed, {"note": "no start"}), 409, "PRICE_VERSION_START_REQUIRED")


# --- the total the cashier saw ----------------------------------------------------------------


def _invoice_of(d: Desk, visit: Any) -> dict[str, Any]:
    body: dict[str, Any] = ok(
        d.cashier.api.post("/api/billing/invoices", {"visit_id": visit.pk}), 201
    )
    return body


def test_a_total_nobody_told_the_patient_is_refused_and_the_new_one_is_shown(d: Desk) -> None:
    svc = fin.priced("lab", "100.00")
    v = fin.visit()
    fin.order(v, d.doctor.user, svc)
    inv = _invoice_of(d, v)
    _reprice_now(svc, "150.00")
    url = f"/api/billing/invoices/{inv['id']}"
    body = error(
        d.cashier.api.post(f"{url}/approve", {"seen_total": inv["patient_total"]}),
        409,
        "INVOICE_TOTAL_CHANGED",
    )
    assert body["details"] == {"seen": "100.00", "current": "150.00"}
    shown = ok(d.cashier.api.get(url))
    assert (shown["status"], shown["number"], shown["patient_total"]) == ("draft", None, "150.00")
    assert shown["lines"][0]["unit_price"] == "150.00"
    # The old total is still refused; the shown one is approved.
    error(
        d.cashier.api.post(f"{url}/approve", {"seen_total": "100.00"}),
        409,
        "INVOICE_TOTAL_CHANGED",
    )
    done = ok(d.cashier.api.post(f"{url}/approve", {"seen_total": shown["patient_total"]}))
    assert (done["status"], done["patient_total"]) == ("approved", "150.00")
    fin.assert_books_balance()


def test_a_client_that_sends_no_total_is_held_to_the_stored_draft(d: Desk) -> None:
    svc = fin.priced("lab", "100.00")
    v = fin.visit()
    fin.order(v, d.doctor.user, svc)
    inv = _invoice_of(d, v)
    _reprice_now(svc, "90.00")  # cheaper is a change too: the cashier says the real total
    url = f"/api/billing/invoices/{inv['id']}/approve"
    error(d.cashier.api.post(url), 409, "INVOICE_TOTAL_CHANGED")
    assert ok(d.cashier.api.post(url))["patient_total"] == "90.00"


def test_only_the_patients_total_counts(d: Desk) -> None:
    """The payer's part may move with the prices; the patient was told a co-pay."""
    payer = fin.payer(copay="30.00")
    svc = fin.priced("lab", "100.00")
    v = fin.visit(payer_obj=payer)
    fin.order(v, d.doctor.user, svc)
    inv = _invoice_of(d, v)
    assert inv["patient_total"] == "30.00"
    _reprice_now(svc, "150.00")
    done = ok(
        d.cashier.api.post(f"/api/billing/invoices/{inv['id']}/approve", {"seen_total": "30.00"})
    )
    assert (done["patient_total"], done["payer_total"]) == ("30.00", "120.00")


def test_a_payer_list_changed_now_prices_only_its_own_patients(d: Desk) -> None:
    contract = PriceList.objects.create(code="INS9", name_ar="ع", name_en="C", kind="payer")
    payer = fin.payer(percent="50", price_list=contract)
    svc = fin.priced("lab", "100.00")
    fin.set_price(svc, "80.00", price_list=contract)
    _reprice_now(svc, "120.00", plist=contract)
    results = {}
    for name, obj in (("insured", payer), ("cash", None)):
        v = fin.visit(payer_obj=obj)
        fin.order(v, d.doctor.user, svc)
        results[name] = fin.invoice(v, d.cashier.user).gross_total
    assert results == {"insured": D("120.00"), "cash": D("100.00")}


def test_walk_in_pharmacy_sale_is_held_to_the_total_told_to_the_customer(d: Desk) -> None:
    """The pharmacy tells the total, the cashier approves later: the same rule covers it."""
    svc = fin.priced("drug", "300.00")
    sale = ok(
        d.cashier.api.post(
            "/api/pharmacy/sales",
            {
                "customer": {"full_name": "Walk In", "sex": "male", "phone": ""},
                "items": [{"service_id": svc.pk, "quantity": 2}],
            },
        ),
        201,
    )
    assert sale["patient_total"] == "600.00"
    _reprice_now(svc, "350.00")
    prices = ok(d.cashier.api.get("/api/pharmacy/sale/services"))
    assert {p["service_id"]: p["unit_price"] for p in prices}[svc.pk] == "350.00"
    url = f"/api/billing/invoices/{sale['id']}/approve"
    error(d.cashier.api.post(url, {"seen_total": "600.00"}), 409, "INVOICE_TOTAL_CHANGED")
    done = ok(d.cashier.api.post(url, {"seen_total": "700.00"}))
    assert done["patient_total"] == "700.00"


def test_a_percent_discount_follows_the_new_price_and_is_told_again(d: Desk) -> None:
    svc = fin.priced("lab", "100.00")
    v = fin.visit()
    fin.order(v, d.doctor.user, svc)
    inv = _invoice_of(d, v)
    line = InvoiceLine.objects.get(invoice_id=inv["id"])
    billing.apply_discount(
        line, actor=d.sup.user, reason=b.reason("discount").code, percent=D("10")
    )
    _reprice_now(svc, "200.00")
    url = f"/api/billing/invoices/{inv['id']}/approve"
    body = error(d.sup.api.post(url, {"seen_total": "90.00"}), 409, "INVOICE_TOTAL_CHANGED")
    assert body["details"]["current"] == "180.00"
    assert ok(d.sup.api.post(url, {"seen_total": "180.00"}))["patient_total"] == "180.00"


# --- the database guards ----------------------------------------------------------------------


def _raw_version(at: datetime, **extra: Any) -> PriceListVersion:
    row = PriceListVersion(
        price_list=fin.cash_list(),
        effective_from=timezone.localdate(at),
        starts_at=at,
        start_reason="raw",
        started_by=fin.staff("manager"),
    )
    for name, value in extra.items():
        setattr(row, name, value)
    row.save()
    return row


def test_db_refuses_a_start_at_or_before_an_approval_it_would_reprice() -> None:
    _svc, draft, cashier = _draft()
    inv = billing.approve_invoice(draft, actor=cashier)
    at = fin.some(inv.approved_at)
    for moment in (at, at - timedelta(seconds=1), at - timedelta(days=400)):
        b.db_rejects(partial(_raw_version, moment), "PRICE_VERSION_BACKDATED")
    assert _raw_version(timezone.now()).starts_at > at


def test_db_refuses_moving_a_version_across_an_approval() -> None:
    svc, draft, cashier = _draft()
    planned = catalog.derive_version(
        fin.cash_list(),
        effective_from=timezone.localdate() + timedelta(days=5),
        actor=fin.staff("manager"),
        changes={svc.pk: D("1.00")},
    )
    at = fin.some(billing.approve_invoice(draft, actor=cashier).approved_at)
    past = at - timedelta(hours=1)
    b.db_rejects(
        lambda: PriceListVersion.objects.filter(pk=planned.pk).update(
            starts_at=past,
            effective_from=timezone.localdate(past),
            start_reason="raw",
            started_by=cashier,
        ),
        "PRICE_VERSION_",
    )
    planned.refresh_from_db()
    assert planned.starts_at > at


def test_db_fixes_the_start_of_a_version_in_effect() -> None:
    svc, *_ = _draft()
    started = _reprice_now(svc, "150.00")
    later = timezone.now() + timedelta(days=3)
    b.db_rejects(
        lambda: PriceListVersion.objects.filter(pk=started.pk).update(
            starts_at=later, effective_from=timezone.localdate(later)
        ),
        "PRICE_VERSION_LOCKED",
    )


def test_db_keeps_the_day_and_the_moment_together_and_asks_who_and_why() -> None:
    now = timezone.now() + timedelta(days=1)
    b.db_rejects(
        lambda: _raw_version(now, effective_from=timezone.localdate(now) + timedelta(days=1)),
        "catalog_pricelistversion_day_of_start",
    )
    noon = timezone.localtime(now).replace(hour=12, minute=0, second=0, microsecond=0)
    documented = "catalog_pricelistversion_start_documented"
    b.db_rejects(lambda: _raw_version(noon, start_reason=""), documented)
    b.db_rejects(lambda: _raw_version(noon, started_by=None), documented)


def test_db_still_locks_the_prices_a_frozen_line_used_after_a_change_now() -> None:
    svc, draft, cashier = _draft("100.00")
    inv = billing.approve_invoice(draft, actor=cashier)
    _reprice_now(svc, "150.00")
    old = inv.lines.get().price_list_version
    b.db_rejects(
        lambda: PriceItem.objects.filter(version=old, service=svc).update(unit_price=D("1.00")),
        "PRICE_VERSION_LOCKED",
    )
    b.db_rejects(lambda: InvoiceLine.objects.filter(invoice=inv).update(unit_price=D("150.00")))
