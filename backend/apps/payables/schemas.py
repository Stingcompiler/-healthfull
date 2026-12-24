"""Schemas of ``/api/payables`` (FEATURES 6.13, 8.16, ADR 0036). Money is a decimal string with
two places (ARCHITECTURE 4.3); every class starts with ``Payable`` so that no OpenAPI component
collides with another app's."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Field, Schema

from apps.billing.schemas import ApproverIn

PayableMoney = Annotated[str, Field(pattern=r"^-?[0-9]+\.[0-9]{2}$", examples=["400.00"])]
#: An amount typed by a person; ``domain.money`` judges it.
PayableAmountIn = Annotated[
    str,
    Field(
        min_length=1, max_length=20, pattern=r"^[^.٫]*(?:[.٫]\S{0,2})?\s*$", examples=["2500.50"]
    ),
]
PayableText = Annotated[str, Field(max_length=500)]
PayableKind = Literal["expense", "supplier", "doctor"]
PayableStatus = Literal["requested", "approved", "paid", "rejected"]
PayableRoute = Literal["drawer", "safe", "bank"]
PayableEntryKind = Literal["opening", "receipt", "return", "payment", "reversal"]


class PayableNameOut(Schema):
    id: int
    code: str
    name_ar: str
    name_en: str


class PayableUserOut(Schema):
    id: int
    username: str
    full_name_ar: str
    full_name_en: str


class PayableCategoryOut(PayableNameOut):
    active: bool


class PayableCategoryIn(Schema):
    name_ar: Annotated[str, Field(max_length=120)] = ""
    name_en: Annotated[str, Field(max_length=120)] = ""


class PayableCategoryUpdateIn(PayableCategoryIn):
    active: bool


class PayableOptionsOut(Schema):
    today: date
    accounts_started_at: datetime | None = Field(
        ..., description="Null until a manager starts the supplier accounts"
    )
    second_approval_above: PayableMoney | None = Field(
        ..., description="Vouchers above this need a second person; null = no limit"
    )
    categories: list[PayableCategoryOut] = Field(..., description="In use only")
    banks: list[PayableNameOut]


# --- supplier accounts -----------------------------------------------------------------------


class PayableAgingOut(Schema):
    days_0_30: PayableMoney
    days_31_60: PayableMoney
    days_61_90: PayableMoney
    days_over_90: PayableMoney


class PayableSupplierRowOut(Schema):
    supplier: PayableNameOut
    phone: str
    owed: PayableMoney = Field(..., description="Open debts")
    advance: PayableMoney = Field(..., description="Paid or returned, not used on a debt yet")
    balance: PayableMoney = Field(..., description="owed less advance")
    promised: PayableMoney = Field(..., description="Debts that waiting vouchers will pay")
    oldest_days: int | None
    aging: PayableAgingOut


class PayableSuppliersOut(Schema):
    started_at: datetime | None
    today: date
    owed: PayableMoney
    advance: PayableMoney
    aging: PayableAgingOut
    suppliers: list[PayableSupplierRowOut]


class PayableOpenItemOut(Schema):
    id: int
    kind: PayableEntryKind
    document: str
    supplier_invoice_no: str
    dated: date
    days: int
    amount: PayableMoney
    open: PayableMoney
    promised: PayableMoney = Field(..., description="Asked for by waiting vouchers")


class PayableSupplierOut(PayableSupplierRowOut):
    started_at: datetime | None
    today: date
    debts: list[PayableOpenItemOut] = Field(..., description="Still owed, oldest first")
    advances: list[PayableOpenItemOut]


class PayableEntryOut(Schema):
    id: int
    kind: PayableEntryKind
    recorded_at: datetime
    recorded_by: PayableUserOut
    dated: date
    document: str
    receipt_id: int | None
    voucher_id: int | None
    supplier_invoice_no: str
    note: str
    amount: PayableMoney = Field(..., description="Positive: owed more; negative: owed less")
    balance: PayableMoney = Field(..., description="Owed after this entry")
    reversed: bool
    reversible: bool = Field(..., description="An opening balance that still stands")


class PayableOpeningIn(Schema):
    amount: PayableAmountIn = Field(..., description="Owed; below zero the supplier holds it")
    dated: date
    note: PayableText = ""


class PayableReasonIn(Schema):
    reason: Annotated[str, Field(min_length=1, max_length=500)]


# --- vouchers --------------------------------------------------------------------------------


class PayableBillIn(Schema):
    debt_id: int
    amount: PayableAmountIn


class PayableBankIn(Schema):
    bank: Annotated[str, Field(min_length=1, max_length=20)]
    reference: Annotated[str, Field(min_length=1, max_length=100)]
    transfer_date: date | None = None


class PayablePayIn(Schema):
    transfer: PayableBankIn | None = Field(None, description="For a voucher paid by the bank")


class PayableVoucherIn(Schema):
    kind: PayableKind
    amount: PayableAmountIn
    route: PayableRoute
    description: PayableText = ""
    payee: Annotated[str, Field(max_length=200)] = ""
    document_no: Annotated[str, Field(max_length=60)] = ""
    category_id: int | None = Field(None, description="An expense")
    supplier_id: int | None = Field(None, description="A supplier payment")
    statement_id: int | None = Field(None, description="A doctor's approved statement")
    bills: Annotated[list[PayableBillIn], Field(max_length=200)] | None = Field(
        None, description="Debts to settle; null = the oldest first"
    )
    allow_advance: bool = Field(False, description="What settles no debt is an advance")
    pay_now: bool = Field(
        False, description="Pay it at once from the safe or the bank, when it is approved"
    )
    transfer: PayableBankIn | None = None


class PayableDrawerExpenseIn(Schema):
    category_id: int
    amount: PayableAmountIn
    payee: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(min_length=1, max_length=500)]
    document_no: Annotated[str, Field(max_length=60)] = ""
    approver: ApproverIn | None = Field(
        None, description="A supervisor approving at the desk; the money is then paid at once"
    )


class PayableRejectIn(Schema):
    note: Annotated[str, Field(min_length=1, max_length=500)]


class PayableReverseIn(PayableReasonIn):
    route: PayableRoute = Field(..., description="Where the money came back to")


class PayableStatementRefOut(Schema):
    id: int
    number: str
    period_start: date


class PayableMoneyOutOut(Schema):
    route: PayableRoute
    at: datetime
    by: PayableUserOut
    shift_number: str | None
    bank: PayableNameOut | None
    reference: str
    transfer_date: date | None


class PayableReversalOut(Schema):
    reason: str
    at: datetime
    by: PayableUserOut
    route: PayableRoute
    shift_number: str | None


class PayableVoucherOut(Schema):
    id: int
    number: str
    kind: PayableKind
    status: PayableStatus
    reversed: bool
    amount: PayableMoney
    route: PayableRoute
    payee: str
    description: str
    document_no: str
    category: PayableNameOut | None
    supplier: PayableNameOut | None
    statement: PayableStatementRefOut | None
    requested_by: PayableUserOut
    requested_at: datetime
    decided_by: PayableUserOut | None
    decided_at: datetime | None
    decision_note: str
    same_person: bool = Field(..., description="Approved by whoever asked for it")
    paid: PayableMoneyOutOut | None
    reversal: PayableReversalOut | None


class PayableVoucherBillOut(Schema):
    debt_id: int
    kind: PayableEntryKind
    document: str
    supplier_invoice_no: str
    dated: date
    amount: PayableMoney


class PayableVoucherDetailOut(PayableVoucherOut):
    bills: list[PayableVoucherBillOut]
    advance: PayableMoney = Field(..., description="The part that settles no debt")
    can_approve: bool = Field(..., description="The reader may approve it now")
    needs_second_person: bool = Field(..., description="Above the center's limit")
    return_routes: list[PayableRoute] = Field(
        ..., description="Where its money may come back to if it is reversed"
    )


# --- the drawer ------------------------------------------------------------------------------


class PayableDrawerOut(Schema):
    shift_number: str | None = Field(..., description="The reader's open shift")
    expected_cash: PayableMoney | None = Field(..., description="Cash expected in it now")
    second_approval_above: PayableMoney | None
    categories: list[PayableCategoryOut]
    to_pay: list[PayableVoucherOut] = Field(..., description="Approved, waiting for a drawer")
    mine: list[PayableVoucherOut] = Field(
        ..., description="Asked for or paid by the reader, newest first (last 50)"
    )


# --- doctors ---------------------------------------------------------------------------------


class PayableStatementOut(Schema):
    id: int
    number: str
    doctor_name_ar: str
    doctor_name_en: str
    period_start: date
    approved_at: datetime
    amount_due: PayableMoney
    paid: PayableMoney
    waiting: PayableMoney = Field(..., description="Asked for, not paid yet")
    remaining: PayableMoney
