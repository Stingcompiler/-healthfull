"""e2e builders of the payables module (``manage.py e2e_fixture``, test databases only).

Goods come into the main store, of an item no other spec counts, and money leaves the safe or
the bank: no other spec's shift or shelf changes. Supplier accounts start once and stay started.

``supplier_case``: a new supplier that is owed two receipts of 10,000 and 5,000.

``payables_screens``: the module's screens with data in them for the responsive matrix, built
once (idempotent), with names as long as a real center writes them.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.e2e.fixtures import Json, Params, fixture, run_nested
from apps.core.models import User
from apps.doctor_shares.models import DoctorStatement
from apps.payments import money_out
from apps.payments.models import Bank
from apps.pharmacy import services as stock
from apps.pharmacy.models import GoodsReceipt, Item, Store, Supplier

from . import accounts, vouchers
from .models import ExpenseCategory, PaymentVoucher, SupplierAccountsStart

ITEM = "DRG-COART"
PREFIX = "SUP-PAY"
SCREENS = "SUP-PAYSCREEN"


def _start(manager: User) -> None:
    if accounts.started() is None:
        accounts.start_accounts(actor=manager)


def _receipt(
    supplier: Supplier, units: int, cost: str, *, actor: User, days_ago: int = 0
) -> GoodsReceipt:
    n = GoodsReceipt.objects.count() + 1
    receipt = stock.create_receipt(
        supplier=supplier,
        store=Store.objects.get(code="MAIN"),
        actor=actor,
        supplier_invoice_no=f"INV-{supplier.code}-{n:05d}",
        supplier_invoice_date=timezone.localdate() - timedelta(days=days_ago),
    )
    stock.add_receipt_line(
        receipt,
        item=Item.objects.get(service__code=ITEM),
        batch_no=f"PAY-{n:05d}",
        expiry_date=timezone.localdate() + timedelta(days=500),
        quantity=units,
        unit_cost=Decimal(cost),
        actor=actor,
    )
    return stock.post_receipt(receipt, actor=actor)


def _supplier_json(supplier: Supplier) -> Json:
    return {
        "id": supplier.pk,
        "code": supplier.code,
        "name_ar": supplier.name_ar,
        "name_en": supplier.name_en,
    }


@fixture(
    "supplier_case",
    summary=(
        "A new supplier that is owed two receipts, 10,000 (invoiced 40 days ago) and 5,000 "
        "(today). Starts the supplier accounts. Returns the supplier and the receipts."
    ),
    params=(),
)
def supplier_case(p: Params) -> Json:
    pharmacist = p.user("pharmacist", "pharmacist")
    _start(p.user("manager", "manager"))
    n = Supplier.objects.count() + 1
    supplier = stock.create_supplier(
        actor=pharmacist,
        code=f"{PREFIX}{n}",
        name_ar=f"مورد الديون {n}",
        name_en=f"Debt supplier {n}",
    )
    receipts = [
        _receipt(supplier, 100, "100", actor=pharmacist, days_ago=40),
        _receipt(supplier, 50, "100", actor=pharmacist),
    ]
    return {
        "supplier": _supplier_json(supplier),
        "receipts": [{"id": r.pk, "number": r.number} for r in receipts],
    }


def _screens(p: Params) -> Supplier:
    pharmacist, manager = p.user("pharmacist", "pharmacist"), p.user("manager", "manager")
    accountant = p.user("accountant", "accountant")
    supplier = stock.create_supplier(
        actor=pharmacist,
        code=SCREENS,
        name_ar="شركة النيل الأزرق لاستيراد الأدوية والمستلزمات الطبية المحدودة",
        name_en="Blue Nile Pharmaceuticals and Medical Supplies Import Company Limited",
    )
    first_day = timezone.localdate(SupplierAccountsStart.objects.get().started_at)
    for days, amount in ((100, "185000.00"), (45, "92500.50")):
        accounts.add_opening(
            supplier,
            amount=Decimal(amount),
            dated=first_day - timedelta(days=days),
            note="Old invoice from before the accounts, agreed with the supplier's agent",
            actor=manager,
        )
    _receipt(supplier, 200, "1250", actor=pharmacist, days_ago=5)
    transfer = money_out.From("bank", Bank.objects.get(code="BOK"), "PAYSCREEN-000123456789")
    paid = vouchers.request_supplier(
        supplier=supplier, amount=Decimal("200000.00"), route="bank", actor=manager
    )
    vouchers.pay(paid.pk, source=transfer, actor=accountant)
    vouchers.request_supplier(
        supplier=supplier,
        amount=Decimal("50000.00"),
        route="safe",
        actor=accountant,
        description="Second part of the old invoices",
    )
    rent = ExpenseCategory.objects.get(code="RENT")
    owner = "ورثة المرحوم عبد الرحمن محمد أحمد الأمين"
    for route, amount, text in (
        ("safe", "350000.00", "إيجار مبنى المركز عن شهر كامل مع نصيب المركز من صيانة المولد"),
        ("drawer", "4500.00", "Diesel for the generator, two jerrycans, because the mains failed"),
    ):
        made = vouchers.request_expense(
            category=rent,
            amount=Decimal(amount),
            route=route,
            payee=owner,
            description=text,
            actor=manager,
            document_no="R-2026-0091",
        )
        if route == "safe":
            vouchers.pay(made.pk, source=money_out.From("safe"), actor=accountant)
    statement = DoctorStatement.objects.get(
        pk=run_nested("doctor_shares_screens", {})["approved"]["id"]
    )
    vouchers.request_doctor(
        statement=statement, amount=Decimal("1000.00"), route="bank", actor=accountant
    )
    return supplier


@fixture(
    "payables_screens",
    summary=(
        "Populated supplier, voucher, expense and doctor payout screens for the responsive "
        "matrix, built once (idempotent). Returns the supplier and one voucher of each kind."
    ),
    params=(),
)
def payables_screens(p: Params) -> Json:
    manager = p.user("manager", "manager")
    # Workers resolve their routes at the same time: one builds, the others read.
    list(User.objects.select_for_update().filter(pk=manager.pk).values_list("pk", flat=True))
    _start(manager)
    supplier = Supplier.objects.filter(code=SCREENS).first() or _screens(p)
    mine = PaymentVoucher.objects.filter(supplier=supplier).order_by("id")
    paid, waiting = mine.filter(status="paid")[0], mine.filter(status="requested")[0]
    return {
        "supplier": _supplier_json(supplier),
        "paid": {"id": paid.pk, "number": paid.number},
        "waiting": {"id": waiting.pk, "number": waiting.number},
        "today": timezone.localdate().isoformat(),
    }
