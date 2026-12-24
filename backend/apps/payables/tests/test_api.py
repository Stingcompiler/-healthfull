"""``/api/payables`` and the receipt side of supplier accounts, and who may use them (ADR 0036)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.core.management.commands.export_openapi import render_schema
from apps.core.permissions import PERMISSIONS
from apps.payables.models import PaymentVoucher
from apps.payables.tests.scene import Books, books_agree
from apps.payments.models import MoneyOut
from apps.payments.tests import api_kit as kit
from apps.pharmacy.models import StockAdjustment
from conftest import TEST_PASSWORD

D = Decimal
pytestmark = pytest.mark.django_db
URL = "/api/payables"
_CODES = ("view", "record", "approve", "manage", "pay_from_drawer")


@pytest.fixture
def c() -> Books:
    return Books()


@pytest.fixture
def desk(make_user: Any) -> kit.Desk:
    return kit.desk(make_user)


def _transfer(reference: str) -> dict[str, Any]:
    return {"bank": "BOK", "reference": reference}


def _expense(c: Books, **over: Any) -> dict[str, Any]:
    return {
        "kind": "expense",
        "category_id": c.rent.pk,
        "amount": "500",
        "route": "safe",
        "payee": "Landlord",
        "description": "January rent",
        **over,
    }


# --- who may -------------------------------------------------------------------------------


def _reads(c: Books) -> list[str]:
    voucher = c.expense()
    return [
        f"{URL}/options",
        f"{URL}/suppliers",
        f"{URL}/suppliers/{c.supplier.pk}",
        f"{URL}/suppliers/{c.supplier.pk}/entries",
        f"{URL}/categories",
        f"{URL}/vouchers",
        f"{URL}/vouchers/{voucher.pk}",
        f"{URL}/doctor-statements",
    ]


def test_only_the_offices_read_the_books(c: Books, desk: kit.Desk) -> None:
    for url in _reads(c):
        for reader in (desk.accountant, desk.manager):
            assert reader.api.get(url).status_code == 200, url
        for other in (desk.doctor, desk.cashier, desk.sup):
            assert other.api.get(url).status_code == 403, url


def test_a_doctor_and_a_pharmacist_see_no_drawer(c: Books, desk: kit.Desk, make_user: Any) -> None:
    pharmacist = kit.actor(make_user, "pharm", "pharmacist")
    for reader in (desk.doctor, pharmacist, desk.accountant):
        assert reader.api.get(f"{URL}/drawer").status_code == 403
    assert desk.cashier.api.get(f"{URL}/drawer").status_code == 200


def test_seeing_is_not_acting(c: Books, desk: kit.Desk) -> None:
    voucher = c.expense(actor=c.accountant)
    acts = [
        (f"{URL}/vouchers/{voucher.pk}/approve", {}),
        (f"{URL}/vouchers/{voucher.pk}/reverse", {"reason": "x", "route": "safe"}),
        (f"{URL}/categories", {"name_ar": "x", "name_en": "y"}),
        (f"{URL}/start", {}),
    ]
    for url, body in acts:
        for who in (desk.accountant, desk.cashier, desk.doctor):
            kit.error(who.api.post(url, body), 403, "PERMISSION_DENIED")


def test_every_code_of_the_module_is_registered() -> None:
    codes = {code for code in PERMISSIONS if code.startswith("payables.")}
    assert codes == {
        f"payables.{x}" for x in ["view", "record", "approve", "manage", "pay_from_drawer"]
    }


# --- supplier accounts -----------------------------------------------------------------------


def test_accounts_start_once_and_openings_are_entered_by_hand(desk: kit.Desk) -> None:
    c = Books(start=False)
    c.receive("5.00")  # before the accounts: paid for in some other way
    assert kit.ok(desk.manager.api.get(f"{URL}/suppliers"))["started_at"] is None
    opening = {"amount": "300", "dated": str(timezone.localdate() - timedelta(days=45))}
    url = f"{URL}/suppliers/{c.supplier.pk}/openings"
    kit.error(desk.accountant.api.post(url, opening), 409, "SUPPLIER_ACCOUNTS_NOT_STARTED")

    started = kit.ok(desk.manager.api.post(f"{URL}/start", {}))
    assert (started["started_at"] is not None, started["owed"]) == (True, "0.00")
    kit.error(desk.manager.api.post(f"{URL}/start", {}), 409, "SUPPLIER_ACCOUNTS_STARTED")

    page = kit.ok(desk.accountant.api.post(url, opening))
    assert (page["owed"], page["aging"]["days_31_60"], page["oldest_days"]) == (
        "300.00",
        "300.00",
        45,
    )
    (entry,) = kit.ok(desk.accountant.api.get(f"{URL}/suppliers/{c.supplier.pk}/entries"))["items"]
    assert (entry["kind"], entry["reversible"]) == ("opening", True)
    undo = f"{URL}/entries/{entry['id']}/reverse"
    kit.error(desk.accountant.api.post(undo, {"reason": "typo"}), 403, "PERMISSION_DENIED")
    assert kit.ok(desk.manager.api.post(undo, {"reason": "typo"}))["owed"] == "0.00"
    books_agree()


def test_a_supplier_page_shows_debts_advances_and_a_running_balance(
    c: Books, desk: kit.Desk
) -> None:
    first = c.receive("10.00", invoice_no="INV-7", invoiced=timezone.localdate() - timedelta(40))
    c.receive("5.00")
    body = {
        "kind": "supplier",
        "supplier_id": c.supplier.pk,
        "amount": "120",
        "route": "bank",
        "pay_now": True,
        "transfer": _transfer("TR-1"),
    }
    paid = kit.ok(desk.manager.api.post(f"{URL}/vouchers", body), 201)
    assert (paid["status"], paid["paid"]["reference"], paid["advance"]) == ("paid", "TR-1", "0.00")
    assert [(x["document"], x["amount"]) for x in paid["bills"]] == [
        (first.number, "100.00"),
        (paid["bills"][1]["document"], "20.00"),
    ]
    assert paid["description"] == ", ".join(x["document"] for x in paid["bills"])
    page = kit.ok(desk.accountant.api.get(f"{URL}/suppliers/{c.supplier.pk}"))
    assert [(x["amount"], x["open"]) for x in page["debts"]] == [("50.00", "30.00")]
    assert (page["owed"], page["balance"]) == ("30.00", "30.00")
    entries = kit.ok(desk.accountant.api.get(f"{URL}/suppliers/{c.supplier.pk}/entries"))["items"]
    assert [(e["amount"], e["balance"]) for e in entries] == [
        ("-120.00", "30.00"),
        ("50.00", "150.00"),
        ("100.00", "100.00"),
    ]
    assert entries[2]["supplier_invoice_no"] == "INV-7"

    over = {**body, "amount": "80", "transfer": _transfer("TR-2")}
    kit.error(desk.manager.api.post(f"{URL}/vouchers", over), 409, "SUPPLIER_ADVANCE_CONFIRM")
    made = kit.ok(desk.manager.api.post(f"{URL}/vouchers", {**over, "allow_advance": True}), 201)
    assert made["advance"] == "50.00"
    row = kit.ok(desk.manager.api.get(f"{URL}/suppliers"))["suppliers"][0]
    assert (row["owed"], row["advance"], row["balance"]) == ("0.00", "50.00", "-50.00")
    books_agree()


# --- vouchers --------------------------------------------------------------------------------


def test_a_voucher_waits_for_a_manager_then_is_paid_and_taken_back(
    c: Books, desk: kit.Desk
) -> None:
    acc, mgr = desk.accountant.api, desk.manager.api
    made = kit.ok(acc.post(f"{URL}/vouchers", _expense(c, route="bank")), 201)
    url = f"{URL}/vouchers/{made['id']}"
    assert (made["status"], made["can_approve"]) == ("requested", False)
    kit.error(acc.post(f"{url}/pay", {"transfer": _transfer("R1")}), 409, "VOUCHER_NOT_APPROVED")
    approved = kit.ok(mgr.post(f"{url}/approve", {}))
    assert (approved["status"], approved["same_person"]) == ("approved", False)
    kit.error(acc.post(f"{url}/pay", {}), 409, "BANK_REQUIRED")
    paid = kit.ok(acc.post(f"{url}/pay", {"transfer": _transfer("R1")}))
    assert (paid["status"], paid["return_routes"]) == ("paid", ["bank"])
    back = kit.ok(mgr.post(f"{url}/reverse", {"reason": "paid twice", "route": "bank"}))
    assert (back["reversed"], back["reversal"]["reason"]) == (True, "paid twice")
    found = kit.ok(acc.get(f"{URL}/vouchers?q=R1&kind=expense&status=paid"))
    assert [v["number"] for v in found["items"]] == [made["number"]]
    assert kit.ok(acc.get(f"{URL}/vouchers?status=requested"))["count"] == 0
    books_agree()


def test_paying_at_once_is_all_or_nothing(c: Books, desk: kit.Desk) -> None:
    used = _expense(c, route="bank", pay_now=True, transfer=_transfer("SAME"))
    kit.ok(desk.manager.api.post(f"{URL}/vouchers", used), 201)
    kit.error(desk.manager.api.post(f"{URL}/vouchers", used), 409, "PAYOUT_REFERENCE_USED")
    # An accountant's voucher is not approved yet, so it cannot be paid in the same step.
    waits = _expense(c, pay_now=True)
    kit.error(desk.accountant.api.post(f"{URL}/vouchers", waits), 409, "VOUCHER_NOT_APPROVED")
    assert PaymentVoucher.objects.count() == 1


def test_a_voucher_says_what_it_pays_for(c: Books, desk: kit.Desk) -> None:
    for kind, field in (("expense", "category_id"), ("supplier", "supplier_id")):
        body = {**_expense(c, kind=kind, category_id=None)}
        got = kit.error(
            desk.manager.api.post(f"{URL}/vouchers", body), 409, "VOUCHER_SUBJECT_REQUIRED"
        )
        assert got["details"]["field"] == field


def test_the_limit_needs_a_second_person(c: Books, desk: kit.Desk) -> None:
    from apps.core.models import Policy

    Policy.objects.update(voucher_second_approval_above=D("400"))
    made = kit.ok(desk.manager.api.post(f"{URL}/vouchers", _expense(c)), 201)
    assert (made["status"], made["needs_second_person"], made["can_approve"]) == (
        "requested",
        True,
        False,
    )
    url = f"{URL}/vouchers/{made['id']}/approve"
    kit.error(desk.manager.api.post(url, {}), 409, "VOUCHER_SECOND_APPROVER")


def test_categories(c: Books, desk: kit.Desk) -> None:
    mgr = desk.manager.api
    names = {"name_ar": "حراسة", "name_en": "Guards"}
    rows = kit.ok(mgr.post(f"{URL}/categories", names), 201)
    new = rows[-1]
    assert (new["name_en"], new["active"]) == ("Guards", True)
    rows = kit.ok(mgr.request("PUT", f"{URL}/categories/{new['id']}", {**names, "active": False}))
    assert rows[-1]["active"] is False
    shown = kit.ok(mgr.get(f"{URL}/options"))["categories"]
    assert new["id"] not in {x["id"] for x in shown}


# --- the drawer ------------------------------------------------------------------------------


def _petty(c: Books, **over: Any) -> dict[str, Any]:
    return {
        "category_id": c.rent.pk,
        "amount": "50",
        "payee": "Shop",
        "description": "Cleaning supplies",
        **over,
    }


def test_a_cashier_pays_from_the_drawer_only_what_was_approved(c: Books, desk: kit.Desk) -> None:
    c.shift(desk.cashier.user, "100.00")
    c.expense("40.00", route="safe")  # not a drawer's business
    cash = desk.cashier.api
    page = kit.ok(cash.post(f"{URL}/drawer/expenses", _petty(c)), 201)
    assert (page["expected_cash"], [v["status"] for v in page["mine"]]) == (
        "100.00",
        ["requested"],
    )
    voucher = page["mine"][0]["id"]
    kit.error(cash.post(f"{URL}/drawer/{voucher}/pay", {}), 409, "VOUCHER_NOT_APPROVED")
    kit.ok(desk.manager.api.post(f"{URL}/vouchers/{voucher}/approve", {}))
    page = kit.ok(cash.get(f"{URL}/drawer"))
    assert [v["id"] for v in page["to_pay"]] == [voucher]
    page = kit.ok(cash.post(f"{URL}/drawer/{voucher}/pay", {}))
    assert (page["expected_cash"], page["to_pay"]) == ("50.00", [])
    # Another cashier sees neither the voucher nor the money.
    assert kit.ok(desk.cashier2.api.get(f"{URL}/drawer"))["mine"] == []
    books_agree()


def test_a_supervisor_at_the_desk_pays_at_once(c: Books, desk: kit.Desk) -> None:
    c.shift(desk.cashier.user, "100.00")
    cash = desk.cashier.api
    login = {"username": desk.manager.username, "password": TEST_PASSWORD}
    page = kit.ok(cash.post(f"{URL}/drawer/expenses", _petty(c, approver=login)), 201)
    assert (page["expected_cash"], page["mine"][0]["status"]) == ("50.00", "paid")
    assert page["mine"][0]["decided_by"]["username"] == desk.manager.username
    kit.error(
        cash.post(f"{URL}/drawer/expenses", _petty(c, amount="60", approver=login)),
        409,
        "CASH_INSUFFICIENT",
    )
    assert (PaymentVoucher.objects.count(), MoneyOut.objects.count()) == (1, 1)
    wrong = {"username": desk.doctor.username, "password": TEST_PASSWORD}
    response = cash.post(f"{URL}/drawer/expenses", _petty(c, approver=wrong))
    assert response.status_code in (403, 409)
    assert PaymentVoucher.objects.count() == 1


def test_a_cashier_takes_back_only_their_own_request(c: Books, desk: kit.Desk) -> None:
    page = kit.ok(desk.cashier.api.post(f"{URL}/drawer/expenses", _petty(c)), 201)
    url = f"{URL}/drawer/{page['mine'][0]['id']}/withdraw"
    kit.error(desk.cashier2.api.post(url, {"note": "x"}), 403, "PERMISSION_DENIED")
    page = kit.ok(desk.cashier.api.post(url, {"note": "not needed"}))
    assert page["mine"][0]["status"] == "rejected"


# --- goods -----------------------------------------------------------------------------------


@pytest.fixture
def pharmacist(make_user: Any) -> kit.Actor:
    return kit.actor(make_user, "pharm", "pharmacist")


def test_a_receipt_paid_on_delivery(c: Books, desk: kit.Desk, pharmacist: kit.Actor) -> None:
    receipt = c.draft("10.00")
    url = f"/api/pharmacy/receipts/{receipt.pk}"
    before = kit.ok(pharmacist.api.get(f"{url}/supplier"))
    assert (before["accounts_started"], before["debt"], before["batches"]) == (True, None, [])
    kit.ok(pharmacist.api.post(f"{url}/post", {"pay_on_delivery": True}))
    owed = kit.ok(pharmacist.api.get(f"{url}/supplier"))
    assert (owed["debt"], owed["open"]) == ("100.00", "100.00")
    voucher = PaymentVoucher.objects.get()
    assert (voucher.route, voucher.status, voucher.amount) == ("drawer", "requested", D("100.00"))
    kit.ok(desk.manager.api.post(f"{URL}/vouchers/{voucher.pk}/approve", {}))
    c.shift(desk.cashier.user)
    kit.ok(desk.cashier.api.post(f"{URL}/drawer/{voucher.pk}/pay", {}))
    assert kit.ok(pharmacist.api.get(f"{url}/supplier"))["open"] == "0.00"
    books_agree()


def test_posting_without_a_body_still_works(c: Books, pharmacist: kit.Actor) -> None:
    receipt = c.draft("10.00")
    kit.ok(pharmacist.api.post(f"/api/pharmacy/receipts/{receipt.pk}/post"))
    assert c.balance() == D("100.00")
    assert not PaymentVoucher.objects.exists()


def test_goods_go_back_from_their_receipt(c: Books, desk: kit.Desk, pharmacist: kit.Actor) -> None:
    receipt = c.receive("10.00")
    batch = receipt.lines.get().batch_id
    url = f"/api/pharmacy/receipts/{receipt.pk}"
    body = {"lines": [{"batch_id": batch, "units": 4}], "note": "broken seals"}
    kit.error(desk.cashier.api.post(f"{url}/returns", body), 403, "PERMISSION_DENIED")
    page = kit.ok(pharmacist.api.post(f"{url}/returns", body), 201)
    (row,) = page["batches"]
    assert (row["received"], row["returned"], row["waiting"], row["returnable"]) == (10, 0, 4, 6)
    assert (page["returns"][0]["units"], page["open"]) == (4, "100.00")
    asked = StockAdjustment.objects.get()
    shown = kit.ok(pharmacist.api.get(f"/api/pharmacy/adjustments/{asked.pk}"))
    assert shown["receipt_number"] == receipt.number
    kit.ok(desk.manager.api.post(f"/api/pharmacy/adjustments/{asked.pk}/approve", {}))
    page = kit.ok(pharmacist.api.get(f"{url}/supplier"))
    assert (page["open"], page["batches"][0]["returned"], page["batches"][0]["returnable"]) == (
        "60.00",
        4,
        6,
    )
    too_many = {"lines": [{"batch_id": batch, "units": 7}]}
    kit.error(pharmacist.api.post(f"{url}/returns", too_many), 409, "RETURN_EXCEEDS_RECEIPT")
    codes = {
        r["code"]
        for r in kit.ok(pharmacist.api.get("/api/pharmacy/options"))["reasons_stock_adjust"]
    }
    assert codes
    assert "RETURNED_TO_SUPPLIER" not in codes
    books_agree()


# --- the contract ----------------------------------------------------------------------------


def test_every_route_is_in_the_contract() -> None:
    schema = render_schema()
    for path in ("suppliers", "vouchers", "drawer", "doctor-statements", "categories"):
        assert f"/api/payables/{path}" in schema
