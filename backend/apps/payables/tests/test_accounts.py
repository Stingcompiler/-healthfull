"""What the center owes its suppliers: receipts, opening balances, returns, advances, age."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from api.errors import PermissionRequired
from apps.core.tests import builders as b
from apps.ledger import services as ledger
from apps.payables import accounts, vouchers
from apps.payables.models import PaymentVoucher, SupplierEntry, SupplierMatch
from apps.payables.tests.scene import Books, books_agree
from apps.pharmacy import services as ps
from domain.errors import DomainError

D = Decimal
pytestmark = pytest.mark.django_db


@pytest.fixture
def c() -> Books:
    return Books()


def refused(code: str, call: Any, *args: Any, **kw: Any) -> DomainError:
    with pytest.raises(DomainError) as exc:
        call(*args, **kw)
    assert exc.value.code == code, exc.value
    return exc.value


# --- the start -----------------------------------------------------------------------------


def test_receipts_before_the_start_never_become_debts() -> None:
    c = Books(start=False)
    before = c.receive("50.00")
    assert not SupplierEntry.objects.exists()
    refused("SUPPLIER_ACCOUNTS_NOT_STARTED", c.owes, "10.00")
    refused(
        "SUPPLIER_ACCOUNTS_NOT_STARTED",
        accounts.add_opening,
        c.supplier,
        D("5.00"),
        dated=timezone.localdate(),
        note="",
        actor=c.accountant,
    )
    refused("SUPPLIER_ACCOUNTS_NOT_STARTED", c.receive, "5.00", pay_on_delivery=True)
    accounts.start_accounts(actor=c.manager)
    assert not SupplierEntry.objects.exists()
    after = c.receive("20.00")
    assert list(SupplierEntry.objects.values_list("receipt_id", "amount")) == [
        (after.pk, D("200.00"))
    ]
    assert before.pk != after.pk
    assert c.balance() == D("200.00")
    refused("SUPPLIER_ACCOUNTS_STARTED", accounts.start_accounts, actor=c.manager)
    books_agree()


def test_only_a_manager_starts_the_accounts() -> None:
    c = Books(start=False)
    with pytest.raises(PermissionRequired):
        accounts.start_accounts(actor=c.accountant)


# --- debts ---------------------------------------------------------------------------------


def test_a_receipt_owes_its_total_dated_by_the_supplier_invoice(c: Books) -> None:
    today = timezone.localdate()
    old, late = today - timedelta(days=45), today + timedelta(days=3)
    receipts = [c.receive("50.00", "30.00", invoiced=day) for day in (old, None, late)]
    debts = [c.debt(r) for r in receipts]
    assert [(d.amount, d.dated) for d in debts] == [
        (D("800.00"), old),
        (D("800.00"), today),
        (D("800.00"), today),
    ]
    assert c.balance() == D("2400.00")
    assert ledger.account_balance("STOCK_PURCHASES", supplier=c.supplier) == D("2400.00")
    assert ledger.account_balance("EXPENSE") == 0  # buying stock is no cost yet
    books_agree()


def test_free_goods_make_no_debt(c: Books) -> None:
    c.receive("0")
    assert not SupplierEntry.objects.exists()
    books_agree()


def test_opening_balances_of_their_own_dates(c: Books) -> None:
    today = timezone.localdate()

    def opening(amount: str, days: int = 60, note: str = "invoice 71") -> SupplierEntry:
        return accounts.add_opening(
            c.supplier,
            D(amount),
            dated=today - timedelta(days=days),
            note=note,
            actor=c.accountant,
        )

    first = opening("300.00")
    opening("200.00", 5)
    refused("OPENING_DUPLICATE", opening, "300.00")
    refused("OPENING_DATE_INVALID", opening, "10.00", -1)
    refused("INVALID_AMOUNT", opening, "0.00")
    assert c.balance() == D("500.00")
    assert ledger.account_balance("OPENING_BALANCE") == D("-500.00")
    with pytest.raises(PermissionRequired):
        accounts.reverse_opening(first.pk, reason="wrong", actor=c.accountant)
    refused("REASON_REQUIRED", accounts.reverse_opening, first.pk, reason=" ", actor=c.manager)
    accounts.reverse_opening(first.pk, reason="wrong supplier", actor=c.manager)
    refused(
        "SUPPLIER_ENTRY_REVERSED", accounts.reverse_opening, first.pk, reason="x", actor=c.manager
    )
    assert c.balance() == D("200.00")
    opening("300.00")  # the right one may be entered again
    opening("300.00", note="invoice 72")  # another debt of the same day and amount
    assert c.balance() == D("800.00")
    books_agree()


def test_what_was_paid_of_a_wrong_opening_balance_becomes_an_advance(c: Books) -> None:
    entry = accounts.add_opening(
        c.supplier, D("300.00"), dated=timezone.localdate(), note="", actor=c.accountant
    )
    waiting = c.owes("100.00", actor=c.accountant)
    refused("SUPPLIER_DEBT_PROMISED", accounts.reverse_opening, entry.pk, reason="x", actor=c.admin)
    vouchers.approve(waiting.pk, actor=c.manager)
    c.pays(waiting)
    accounts.reverse_opening(entry.pk, reason="never owed", actor=c.manager)
    assert c.balance() == D("-100.00")
    assert [i.open for i in accounts.open_credits(c.supplier)] == [D("100.00")]
    assert accounts.open_debts(c.supplier) == []
    c.receive("4.00")  # 40.00, settled from the advance
    assert accounts.open_debts(c.supplier) == []
    assert [i.open for i in accounts.open_credits(c.supplier)] == [D("60.00")]
    books_agree()


# --- goods sent back -----------------------------------------------------------------------


def test_goods_sent_back_lower_the_debt_and_the_stock(c: Books) -> None:
    receipt = c.receive("33.33", "10.00", units=3)  # 99.99 + 30.00
    c.send_back(receipt, 1)
    assert c.debt(receipt).open_amount == D("96.66")
    c.send_back(receipt, 2, 3)  # everything: the receipt is undone
    assert c.debt(receipt).open_amount == 0
    assert c.balance() == 0
    assert ledger.account_balance("STOCK_PURCHASES", supplier=c.supplier) == 0
    assert all(ps.on_hand(ln.batch.item, c.store) == 0 for ln in receipt.lines.all() if ln.batch)
    refused(
        "RETURN_EXCEEDS_RECEIPT",
        ps.request_return,
        receipt,
        lines=[(receipt.lines.first().batch_id, 1)],  # type: ignore[union-attr]
        actor=c.pharmacist,
    )
    books_agree()


def test_goods_already_paid_for_come_back_as_an_advance(c: Books) -> None:
    receipt = c.receive("10.00")
    c.pays(c.owes("100.00"))
    other = c.receive("3.00")
    c.send_back(receipt, 5)
    assert c.debt(receipt).open_amount == 0
    assert c.debt(other).open_amount == 0  # 30 of the 50 paid the oldest open debt
    assert c.balance() == D("-20.00")
    books_agree()


def test_two_returns_never_ask_for_more_than_came(c: Books) -> None:
    receipt = c.receive("10.00")
    batch = receipt.lines.get().batch_id
    ps.request_return(receipt, lines=[(batch, 6)], actor=c.pharmacist, note="")  # type: ignore[list-item]
    refused(
        "RETURN_EXCEEDS_RECEIPT",
        ps.request_return,
        receipt,
        lines=[(batch, 5)],
        actor=c.pharmacist,
    )


def test_goods_go_back_only_from_their_receipt(c: Books) -> None:
    receipt = c.receive("10.00")
    refused(
        "RETURN_NEEDS_RECEIPT",
        ps.request_adjustment,
        store=c.store,
        reason_code="RETURNED_TO_SUPPLIER",
        lines=[(receipt.lines.get().batch_id, -1, "")],
        actor=c.pharmacist,
    )
    refused(
        "RECEIPT_NOT_POSTED", ps.request_return, c.draft("1.00"), lines=[(1, 1)], actor=c.pharmacist
    )


def test_returning_goods_of_before_the_start_only_moves_stock() -> None:
    c = Books(start=False)
    receipt = c.receive("10.00")
    c.send_back(receipt, 2)
    assert not SupplierEntry.objects.exists()
    accounts.start_accounts(actor=c.manager)
    c.send_back(receipt, 3)  # after it, the supplier owes for them
    assert c.balance() == D("-30.00")
    books_agree()


# --- the database's own guards -------------------------------------------------------------


def test_the_account_is_append_only_and_its_entries_true(c: Books) -> None:
    receipt = c.receive("10.00")
    entry = c.debt(receipt)
    b.db_rejects(
        lambda: SupplierEntry.objects.filter(pk=entry.pk).update(amount=D(1)), "APPEND_ONLY"
    )
    b.db_rejects(lambda: SupplierEntry.objects.filter(pk=entry.pk).delete(), "APPEND_ONLY")
    other = c.new_supplier()
    common = {"dated": entry.dated, "created_by": c.admin}
    b.db_rejects(
        lambda: SupplierEntry.objects.create(
            supplier=other, kind="receipt", amount=D("100.00"), receipt=receipt, **common
        ),
        "SUPPLIER_ENTRY_INVALID",
    )
    b.db_rejects(
        lambda: SupplierEntry.objects.create(
            supplier=c.supplier, kind="receipt", amount=D("100.00"), receipt=receipt, **common
        ),
        "payables_entry_receipt_once",
    )
    b.db_rejects(
        lambda: SupplierEntry.objects.create(
            supplier=c.supplier,
            kind="reversal",
            amount=D("-100.00"),
            reversal_of=entry,
            note="x",
            **common,
        ),
        "SUPPLIER_ENTRY_INVALID",
    )


def test_no_debt_is_matched_beyond_itself(c: Books) -> None:
    receipt = c.receive("10.00")
    entry = c.debt(receipt)
    c.pays(c.owes("150.00", allow_advance=True))
    credit = SupplierEntry.objects.get(kind="payment")

    def match(amount: str, debt: SupplierEntry = entry) -> Any:
        return lambda: SupplierMatch.objects.create(
            debt=debt, credit=credit, amount=D(amount), created_by=c.admin
        )

    b.db_rejects(match("0.01"), "SUPPLIER_DEBT_OVERPAID")
    b.db_rejects(match("-100.01"), "SUPPLIER_DEBT_OVERPAID")
    elsewhere = c.debt(c.receive("50.00", supplier=c.new_supplier()))
    b.db_rejects(match("1.00", elsewhere), "SUPPLIER_ENTRY_INVALID")
    bigger = accounts.add_opening(
        c.supplier, D("500.00"), dated=entry.dated, note="", actor=c.accountant
    )
    b.db_rejects(match("0.01", bigger), "SUPPLIER_CREDIT_OVERUSED")  # the advance settled it
    assert PaymentVoucher.objects.count() == 1
