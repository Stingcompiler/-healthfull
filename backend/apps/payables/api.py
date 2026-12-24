"""``/api/payables``: supplier accounts, payment vouchers, expense categories, the cashier's
drawer payouts and what doctors were paid (FEATURES 6.13, 8.16, ADR 0036).

Routers stay thin (ARCHITECTURE 4.2): one ``require_perm``, schema in/out and one call into
``accounts``, ``vouchers``, ``desk`` (commands) or ``queries`` (reads).
"""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest
from ninja import Field, Query, Router, Status
from ninja.errors import AuthenticationError

from api.pagination import PageParams
from api.permissions import require_perm
from api.ping import add_ping
from api.schemas import ERROR_RESPONSES, ErrorOut, Page
from apps.core.models import User
from apps.payables import accounts, desk, queries, services
from apps.payables import vouchers as voucher_services
from apps.payables.schemas import (
    PayableBankIn,
    PayableCategoryIn,
    PayableCategoryOut,
    PayableCategoryUpdateIn,
    PayableDrawerExpenseIn,
    PayableDrawerOut,
    PayableEntryOut,
    PayableKind,
    PayableOpeningIn,
    PayableOptionsOut,
    PayablePayIn,
    PayableReasonIn,
    PayableRejectIn,
    PayableReverseIn,
    PayableStatementOut,
    PayableStatus,
    PayableSupplierOut,
    PayableSuppliersOut,
    PayableVoucherDetailOut,
    PayableVoucherIn,
    PayableVoucherOut,
)
from apps.payments.approvals import ApproverLogin
from apps.pharmacy.models import Supplier
from domain.money import money

payables_router = Router(tags=["payables"])
add_ping(payables_router, "payables")

_READ = {**ERROR_RESPONSES, 404: ErrorOut}


def _user(request: HttpRequest) -> User:
    user = request.user
    if not isinstance(user, User):  # pragma: no cover - the router's auth guarantees a User
        raise AuthenticationError()
    return user


def _transfer(given: PayableBankIn | None) -> desk.Transfer | None:
    return None if given is None else (given.bank, given.reference, given.transfer_date)


class PayableVoucherParams(PageParams):
    status: PayableStatus | None = None
    kind: PayableKind | None = None
    supplier_id: int | None = None
    category_id: int | None = None
    statement_id: int | None = None


class PayableStatementParams(PageParams):
    open_only: bool = Field(False, description="Only statements not paid in full")
    statement_id: int | None = None


@payables_router.get(
    "/options",
    response={200: PayableOptionsOut, **_READ},
    operation_id="payables_get_options",
    summary="Categories, banks, the approval limit and whether supplier accounts started",
)
@require_perm("payables.view")
def get_options(request: HttpRequest) -> Any:
    return queries.options()


# --- supplier accounts -----------------------------------------------------------------------


@payables_router.get(
    "/suppliers",
    response={200: PayableSuppliersOut, **_READ},
    operation_id="payables_list_suppliers",
    summary="What the center owes each supplier, by age",
)
@require_perm("payables.view")
def list_suppliers(request: HttpRequest) -> Any:
    return queries.suppliers()


@payables_router.post(
    "/start",
    response={200: PayableSuppliersOut, **_READ},
    operation_id="payables_start_accounts",
    summary="Start the supplier accounts: receipts posted from now on owe their supplier",
    description="409 SUPPLIER_ACCOUNTS_STARTED.",
)
@require_perm("payables.manage")
def start_accounts(request: HttpRequest) -> Any:
    accounts.start_accounts(actor=_user(request))
    return queries.suppliers()


@payables_router.get(
    "/suppliers/{supplier_id}",
    response={200: PayableSupplierOut, **_READ},
    operation_id="payables_get_supplier",
    summary="One supplier: what is open, and its age",
)
@require_perm("payables.view")
def get_supplier(request: HttpRequest, supplier_id: int) -> Any:
    return queries.supplier(supplier_id)


@payables_router.get(
    "/suppliers/{supplier_id}/entries",
    response={200: Page[PayableEntryOut], **_READ},
    operation_id="payables_list_entries",
    summary="A supplier's account line by line, newest first",
)
@require_perm("payables.view")
def list_entries(request: HttpRequest, supplier_id: int, params: Query[PageParams]) -> Any:
    return queries.entries(supplier_id, page=params.page, page_size=params.page_size)


@payables_router.post(
    "/suppliers/{supplier_id}/openings",
    response={200: PayableSupplierOut, **_READ},
    operation_id="payables_add_opening",
    summary="Enter a debt from before the accounts started",
    description="409 SUPPLIER_ACCOUNTS_NOT_STARTED, OPENING_DATE_INVALID, OPENING_DUPLICATE, "
    "INVALID_AMOUNT.",
)
@require_perm("payables.record")
def add_opening(request: HttpRequest, supplier_id: int, payload: PayableOpeningIn) -> Any:
    accounts.add_opening(
        Supplier.objects.get(pk=supplier_id),
        money(payload.amount),
        dated=payload.dated,
        note=payload.note,
        actor=_user(request),
    )
    return queries.supplier(supplier_id)


@payables_router.post(
    "/entries/{entry_id}/reverse",
    response={200: PayableSupplierOut, **_READ},
    operation_id="payables_reverse_opening",
    summary="Take back a wrong opening balance",
    description="409 SUPPLIER_ENTRY_NOT_OPENING, SUPPLIER_ENTRY_REVERSED, SUPPLIER_DEBT_PROMISED.",
)
@require_perm("payables.approve")
def reverse_opening(request: HttpRequest, entry_id: int, payload: PayableReasonIn) -> Any:
    done = accounts.reverse_opening(entry_id, reason=payload.reason, actor=_user(request))
    return queries.supplier(done.supplier_id)


@payables_router.post(
    "/suppliers/{supplier_id}/use-advance",
    response={200: PayableSupplierOut, **_READ},
    operation_id="payables_use_advance",
    summary="Settle the oldest debts from what the supplier already holds",
    description="409 SUPPLIER_NOTHING_TO_MATCH.",
)
@require_perm("payables.record")
def use_advance(request: HttpRequest, supplier_id: int) -> Any:
    accounts.use_advance(Supplier.objects.get(pk=supplier_id), actor=_user(request))
    return queries.supplier(supplier_id)


# --- expense categories ----------------------------------------------------------------------


@payables_router.get(
    "/categories",
    response={200: list[PayableCategoryOut], **_READ},
    operation_id="payables_list_categories",
    summary="Every expense category, in use or not",
)
@require_perm("payables.view")
def list_categories(request: HttpRequest) -> Any:
    return queries.categories()


@payables_router.post(
    "/categories",
    response={201: list[PayableCategoryOut], **_READ},
    operation_id="payables_create_category",
    summary="Add an expense category; answers every category",
    description="409 CATEGORY_NAME_REQUIRED, CATEGORY_DUPLICATE.",
)
@require_perm("payables.manage")
def create_category(request: HttpRequest, payload: PayableCategoryIn) -> Any:
    services.create_category(name_ar=payload.name_ar, name_en=payload.name_en, actor=_user(request))
    return Status(201, queries.categories())


@payables_router.put(
    "/categories/{category_id}",
    response={200: list[PayableCategoryOut], **_READ},
    operation_id="payables_update_category",
    summary="Rename a category or stop using it; answers every category",
    description="409 CATEGORY_NAME_REQUIRED, CATEGORY_DUPLICATE.",
)
@require_perm("payables.manage")
def update_category(
    request: HttpRequest, category_id: int, payload: PayableCategoryUpdateIn
) -> Any:
    services.update_category(
        category_id,
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        active=payload.active,
        actor=_user(request),
    )
    return queries.categories()


# --- vouchers --------------------------------------------------------------------------------


@payables_router.get(
    "/vouchers",
    response={200: Page[PayableVoucherOut], **_READ},
    operation_id="payables_list_vouchers",
    summary="Payment vouchers, newest first",
)
@require_perm("payables.view")
def list_vouchers(request: HttpRequest, params: Query[PayableVoucherParams]) -> Any:
    return queries.vouchers(**params.dict())


@payables_router.post(
    "/vouchers",
    response={201: PayableVoucherDetailOut, **_READ},
    operation_id="payables_create_voucher",
    summary="Ask for money for an expense, a supplier or a doctor's statement",
    description=(
        "Approved at once when the reader may approve it. 409 VOUCHER_SUBJECT_REQUIRED, "
        "CATEGORY_INACTIVE, PAYEE_REQUIRED, DESCRIPTION_REQUIRED, INVALID_AMOUNT, "
        "SUPPLIER_ACCOUNTS_NOT_STARTED, SUPPLIER_DEBT_OVERPAID, SUPPLIER_ADVANCE_CONFIRM, "
        "VOUCHER_BILLS_DUPLICATE, DOCTOR_STATEMENT_NOT_APPROVED, DOCTOR_STATEMENT_OVERPAID; with "
        "pay_now also those of paying."
    ),
)
@require_perm("payables.record")
def create_voucher(request: HttpRequest, payload: PayableVoucherIn) -> Any:
    bills = payload.bills
    return Status(
        201,
        desk.request(
            actor=_user(request),
            kind=payload.kind,
            amount=money(payload.amount),
            route=payload.route,
            description=payload.description,
            payee=payload.payee,
            document_no=payload.document_no,
            category_id=payload.category_id,
            supplier_id=payload.supplier_id,
            statement_id=payload.statement_id,
            bills=None if bills is None else [(b.debt_id, money(b.amount)) for b in bills],
            allow_advance=payload.allow_advance,
            pay_now=payload.pay_now,
            transfer=_transfer(payload.transfer),
        ),
    )


@payables_router.get(
    "/vouchers/{voucher_id}",
    response={200: PayableVoucherDetailOut, **_READ},
    operation_id="payables_get_voucher",
    summary="One voucher: who asked, approved and paid it, and what it settled",
)
@require_perm("payables.view")
def get_voucher(request: HttpRequest, voucher_id: int) -> Any:
    return queries.voucher(voucher_id, _user(request))


@payables_router.post(
    "/vouchers/{voucher_id}/approve",
    response={200: PayableVoucherDetailOut, **_READ},
    operation_id="payables_approve_voucher",
    summary="Approve a waiting voucher",
    description="409 VOUCHER_NOT_REQUESTED, VOUCHER_SECOND_APPROVER, VOUCHER_OWN_PAYOUT.",
)
@require_perm("payables.approve")
def approve_voucher(request: HttpRequest, voucher_id: int) -> Any:
    voucher_services.approve(voucher_id, actor=_user(request))
    return queries.voucher(voucher_id, _user(request))


@payables_router.post(
    "/vouchers/{voucher_id}/reject",
    response={200: PayableVoucherDetailOut, **_READ},
    operation_id="payables_reject_voucher",
    summary="Refuse a voucher not paid yet, or take back one's own request",
    description="403 on someone else's voucher without payables.approve. 409 "
    "VOUCHER_NOT_REQUESTED, REASON_REQUIRED.",
)
@require_perm("payables.record")
def reject_voucher(request: HttpRequest, voucher_id: int, payload: PayableRejectIn) -> Any:
    voucher_services.reject(voucher_id, note=payload.note, actor=_user(request))
    return queries.voucher(voucher_id, _user(request))


@payables_router.post(
    "/vouchers/{voucher_id}/pay",
    response={200: PayableVoucherDetailOut, **_READ},
    operation_id="payables_pay_voucher",
    summary="Pay an approved voucher from the safe or the bank",
    description=(
        "A drawer voucher is paid by a cashier (payables_pay_drawer_voucher). 409 "
        "VOUCHER_NOT_APPROVED, SUPPLIER_DEBT_OVERPAID, BANK_REQUIRED, BANK_INACTIVE, "
        "REFERENCE_REQUIRED, PAYOUT_REFERENCE_USED, TRANSFER_DATE_FUTURE, CASH_INSUFFICIENT, "
        "SHIFT_NOT_OPEN."
    ),
)
@require_perm("payables.record")
def pay_voucher(request: HttpRequest, voucher_id: int, payload: PayablePayIn) -> Any:
    return desk.pay(voucher_id, transfer=_transfer(payload.transfer), actor=_user(request))


@payables_router.post(
    "/vouchers/{voucher_id}/reverse",
    response={200: PayableVoucherDetailOut, **_READ},
    operation_id="payables_reverse_voucher",
    summary="Take back a paid voucher: its money returned and what it settled is owed again",
    description="409 REASON_REQUIRED, VOUCHER_NOT_PAID, VOUCHER_REVERSED, VOUCHER_OWN_PAYOUT, "
    "PAYOUT_RETURN_ROUTE, SHIFT_NOT_OPEN.",
)
@require_perm("payables.approve")
def reverse_voucher(request: HttpRequest, voucher_id: int, payload: PayableReverseIn) -> Any:
    voucher_services.reverse(
        voucher_id, reason=payload.reason, route=payload.route, actor=_user(request)
    )
    return queries.voucher(voucher_id, _user(request))


# --- the drawer ------------------------------------------------------------------------------


@payables_router.get(
    "/drawer",
    response={200: PayableDrawerOut, **_READ},
    operation_id="payables_get_drawer",
    summary="Vouchers waiting for a drawer, and the reader's own",
)
@require_perm("payables.pay_from_drawer")
def get_drawer(request: HttpRequest) -> Any:
    return queries.drawer(_user(request))


@payables_router.post(
    "/drawer/expenses",
    response={201: PayableDrawerOut, **_READ},
    operation_id="payables_create_drawer_expense",
    summary="Ask for an expense from the drawer; approved at the desk it is paid at once",
    description=(
        "409 CATEGORY_INACTIVE, INVALID_AMOUNT, APPROVER_INVALID, APPROVER_NOT_PERMITTED, "
        "VOUCHER_SECOND_APPROVER, SHIFT_NOT_OPEN, CASH_INSUFFICIENT; 423 ACCOUNT_LOCKED."
    ),
)
@require_perm("payables.pay_from_drawer")
def create_drawer_expense(request: HttpRequest, payload: PayableDrawerExpenseIn) -> Any:
    login = payload.approver
    return Status(
        201,
        desk.drawer_expense(
            actor=_user(request),
            category_id=payload.category_id,
            amount=money(payload.amount),
            payee=payload.payee,
            description=payload.description,
            document_no=payload.document_no,
            approver=None
            if login is None
            else ApproverLogin(request, login.username, login.password),
        ),
    )


@payables_router.post(
    "/drawer/{voucher_id}/pay",
    response={200: PayableDrawerOut, **_READ},
    operation_id="payables_pay_drawer_voucher",
    summary="Pay an approved voucher from the reader's own open shift",
    description="409 VOUCHER_NOT_APPROVED, VOUCHER_ROUTE_DIFFERS, SHIFT_NOT_OPEN, "
    "CASH_INSUFFICIENT, SUPPLIER_DEBT_OVERPAID.",
)
@require_perm("payables.pay_from_drawer")
def pay_drawer_voucher(request: HttpRequest, voucher_id: int) -> Any:
    return desk.drawer_pay(voucher_id, actor=_user(request))


@payables_router.post(
    "/drawer/{voucher_id}/withdraw",
    response={200: PayableDrawerOut, **_READ},
    operation_id="payables_withdraw_drawer_voucher",
    summary="Take back one's own request before it is paid",
    description="403 on someone else's. 409 VOUCHER_NOT_REQUESTED, REASON_REQUIRED.",
)
@require_perm("payables.pay_from_drawer")
def withdraw_drawer_voucher(request: HttpRequest, voucher_id: int, payload: PayableRejectIn) -> Any:
    return desk.drawer_withdraw(voucher_id, note=payload.note, actor=_user(request))


# --- doctors ---------------------------------------------------------------------------------


@payables_router.get(
    "/doctor-statements",
    response={200: Page[PayableStatementOut], **_READ},
    operation_id="payables_list_doctor_statements",
    summary="Approved doctor statements and what was paid of them",
)
@require_perm("payables.view")
def list_doctor_statements(request: HttpRequest, params: Query[PayableStatementParams]) -> Any:
    return queries.statement_payments(
        page=params.page,
        page_size=params.page_size,
        open_only=params.open_only,
        statement_id=params.statement_id,
    )
