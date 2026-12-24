from __future__ import annotations

from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin
from apps.payables.models import (
    ExpenseCategory,
    PaymentVoucher,
    SupplierAccountsStart,
    SupplierEntry,
    SupplierMatch,
    VoucherBill,
    VoucherReversal,
)


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(ReadOnlyAdmin[ExpenseCategory]):
    list_display = ("code", "name_ar", "name_en", "active")


@admin.register(SupplierAccountsStart)
class SupplierAccountsStartAdmin(ReadOnlyAdmin[SupplierAccountsStart]):
    list_display = ("started_at", "started_by")


@admin.register(PaymentVoucher)
class PaymentVoucherAdmin(ReadOnlyAdmin[PaymentVoucher]):
    list_display = ("number", "kind", "payee", "amount", "route", "status", "reversed")
    list_filter = ("status", "kind", "route")
    search_fields = ("number", "payee")


@admin.register(VoucherBill)
class VoucherBillAdmin(ReadOnlyAdmin[VoucherBill]):
    list_display = ("voucher", "debt", "amount")


@admin.register(VoucherReversal)
class VoucherReversalAdmin(ReadOnlyAdmin[VoucherReversal]):
    list_display = ("voucher", "reason", "approved_by", "approved_at")


@admin.register(SupplierEntry)
class SupplierEntryAdmin(ReadOnlyAdmin[SupplierEntry]):
    list_display = ("supplier", "kind", "amount", "dated", "created_by", "created_at")
    list_filter = ("kind",)


@admin.register(SupplierMatch)
class SupplierMatchAdmin(ReadOnlyAdmin[SupplierMatch]):
    list_display = ("debt", "credit", "amount", "created_at")
