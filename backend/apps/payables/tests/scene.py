"""A center with suppliers, money and people, driven through the real services (ADR 0036)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from apps.core.models import User
from apps.core.tests import builders as b
from apps.ledger import services as ledger
from apps.ops import integrity
from apps.payables import accounts, vouchers
from apps.payables.models import ExpenseCategory, PaymentVoucher, SupplierEntry
from apps.payments import money_out
from apps.payments import services as pay
from apps.payments.models import Bank, Shift
from apps.payments.tests import fin
from apps.pharmacy import services as ps
from apps.pharmacy.models import GoodsReceipt, StockAdjustment, Supplier

D = Decimal


class Books:
    def __init__(self, *, start: bool = True) -> None:
        fin.seed()
        self.admin = fin.staff("admin")
        self.manager = fin.staff("manager")
        self.accountant = fin.staff("accountant")
        self.cashier = fin.staff("cashier")
        self.pharmacist = fin.staff("pharmacist")
        self.doctor = fin.staff("doctor")
        self.store = b.store(f"PY{b.n()}")
        self.supplier = self.new_supplier()
        self.rent = ExpenseCategory.objects.get(code="RENT")
        self.bank = Bank.objects.get(code="BOK")
        if start:
            accounts.start_accounts(actor=self.manager)

    def new_supplier(self) -> Supplier:
        return ps.create_supplier(
            actor=self.pharmacist, code=f"SP{b.n()}", name_ar="مورد", name_en="Supplier"
        )

    # --- goods ---

    def draft(
        self,
        *costs: str,
        supplier: Supplier | None = None,
        units: int = 10,
        invoiced: date | None = None,
        invoice_no: str = "",
    ) -> GoodsReceipt:
        """A draft receipt of one item per cost, ``units`` of each at that cost a unit."""
        receipt = ps.create_receipt(
            supplier=supplier or self.supplier,
            store=self.store,
            actor=self.pharmacist,
            supplier_invoice_no=invoice_no,
            supplier_invoice_date=invoiced,
        )
        for cost in costs:
            ps.add_receipt_line(
                receipt,
                item=b.item(generic_name=f"Item {b.n()}"),
                batch_no=f"B{b.n()}",
                expiry_date=timezone.localdate() + timedelta(days=400),
                quantity=units,
                unit_cost=D(cost),
                actor=self.pharmacist,
            )
        return receipt

    def receive(self, *costs: str, **kw: Any) -> GoodsReceipt:
        on_delivery = kw.pop("pay_on_delivery", False)
        return ps.post_receipt(
            self.draft(*costs, **kw), actor=self.pharmacist, pay_on_delivery=on_delivery
        )

    def debt(self, receipt: GoodsReceipt) -> Any:
        """The receipt's entry, with its ``open_amount``."""
        return accounts.with_open(
            SupplierEntry.objects.filter(receipt=receipt, kind="receipt")
        ).get()

    def send_back(self, receipt: GoodsReceipt, *units: int) -> StockAdjustment:
        batches = receipt.lines.order_by("id").values_list("batch_id", flat=True)
        lines = [(pk, n) for pk, n in zip(batches, units, strict=False) if pk and n]
        asked = ps.request_return(receipt, lines=lines, actor=self.pharmacist, note="damaged")
        return ps.approve_adjustment(asked, actor=self.manager)

    # --- money ---

    def shift(self, cashier: User | None = None, cash: str = "1000.00") -> Shift:
        return pay.open_shift(cashier or self.cashier, D(cash))

    def bank_from(self, reference: str = "") -> money_out.From:
        return money_out.From("bank", self.bank, reference or f"T{b.n()}")

    def expense(self, amount: str = "100.00", route: str = "safe", **kw: Any) -> PaymentVoucher:
        return vouchers.request_expense(
            category=kw.pop("category", self.rent),
            amount=D(amount),
            route=route,
            payee=kw.pop("payee", "Landlord"),
            description=kw.pop("description", "Rent"),
            actor=kw.pop("actor", self.manager),
            **kw,
        )

    def owes(
        self,
        amount: str,
        *,
        bills: Sequence[tuple[SupplierEntry, str]] | None = None,
        route: str = "safe",
        **kw: Any,
    ) -> PaymentVoucher:
        """Ask for a payment to the supplier."""
        return vouchers.request_supplier(
            supplier=kw.pop("supplier", self.supplier),
            amount=D(amount),
            route=route,
            description="goods",
            bills=None if bills is None else [(e.pk, D(a)) for e, a in bills],
            actor=kw.pop("actor", self.manager),
            **kw,
        )

    def pays(self, voucher: PaymentVoucher, **kw: Any) -> PaymentVoucher:
        source = kw.pop("source", None) or (
            self.bank_from() if voucher.route == "bank" else money_out.From(voucher.route)
        )
        default = self.cashier if voucher.route == "drawer" else self.accountant
        return vouchers.pay(voucher.pk, source=source, actor=kw.pop("actor", default))

    # --- what the books say ---

    def balance(self, supplier: Supplier | None = None) -> Decimal:
        return ledger.account_balance("SUPPLIER_PAYABLE", supplier=supplier or self.supplier)


def books_agree() -> None:
    """The account, the ledger, the drawers and the stock tell the same story."""
    report = integrity.run([n for n in integrity.CHECKS if n != "search_locale"])
    assert report.ok, {r.name: r.problems for r in report.results if not r.ok}
