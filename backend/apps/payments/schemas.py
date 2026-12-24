"""Schemas of ``/api/payments``: shifts, payments, transfers, refunds and handovers.

Money is a decimal string with two places (ARCHITECTURE 4.3). Shared shapes (names, users,
reasons, patients) come from ``apps.billing.schemas``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from ninja import Field, Schema

from apps.billing.schemas import (
    ApproverIn,
    BillingCenterOut,
    BillingPatientSummaryOut,
    BillingReasonOut,
    BillingUserRefOut,
    MoneyIn,
    MoneyStr,
    NameOut,
    ServiceRefOut,
)

PaymentMethodCode = Literal["cash", "bank_transfer", "qr", "card", "patient_credit"]
VerificationCode = Literal["pending", "confirmed", "rejected"]
RefundStatusCode = Literal["requested", "approved", "sending", "rejected", "paid"]
RefundMethodCode = Literal["cash", "bank_transfer"]
HandoverDestinationCode = Literal["next_shift", "safe", "bank_deposit", "supervisor"]
ReviewOutcomeCode = Literal["approved", "flagged"]


# --- banks (administration, FEATURES 6.1) ----------------------------------------------------

#: A bank's code: upper-case letters, digits, "-" and "_", starting with a letter.
BANK_CODE = r"^[A-Z][A-Z0-9_-]{0,19}$"


class BankOut(Schema):
    id: int
    code: str
    name_ar: str
    name_en: str
    active: bool
    sort_order: int


class BankIn(Schema):
    code: str = Field(..., pattern=BANK_CODE)
    name_ar: str = Field(..., min_length=1, max_length=150)
    name_en: str = Field(..., min_length=1, max_length=150)
    active: bool = True
    sort_order: int = Field(0, ge=0, le=32767)


class BankPatch(Schema):
    """Only the fields sent change; the code never does."""

    name_ar: str | None = Field(None, min_length=1, max_length=150)
    name_en: str | None = Field(None, min_length=1, max_length=150)
    active: bool | None = None
    sort_order: int | None = Field(None, ge=0, le=32767)

    def changes(self) -> dict[str, object]:
        return {k: v for k, v in self.model_dump(exclude_unset=True).items() if v is not None}


# --- shifts ----------------------------------------------------------------------------------


class ShiftReviewOut(Schema):
    outcome: ReviewOutcomeCode
    note: str
    reviewed_by: BillingUserRefOut | None
    reviewed_at: datetime


class ShiftOut(Schema):
    id: int
    number: str
    status: Literal["open", "closed"]
    cashier: BillingUserRefOut
    till: NameOut | None
    opened_at: datetime
    opening_float: MoneyStr
    closed_at: datetime | None
    closed_by: BillingUserRefOut | None
    expected_cash: MoneyStr = Field(..., description="Live while open, frozen at close")
    counted_cash: MoneyStr | None
    variance: MoneyStr | None
    variance_reason: BillingReasonOut | None
    variance_note: str
    review: ShiftReviewOut | None


class MovementsOut(Schema):
    opening_float: MoneyStr
    cash_in: MoneyStr
    cash_refunds: MoneyStr
    handovers_out: MoneyStr
    handovers_in: MoneyStr
    paid_out: MoneyStr = Field(..., description="Vouchers paid from the drawer (ADR 0036)")
    paid_back: MoneyStr = Field(..., description="Money of reversed vouchers put back")


class CollectionOut(Schema):
    cash_confirmed: MoneyStr
    bank_confirmed: MoneyStr
    bank_pending: MoneyStr = Field(..., description="Never counted as collected (FLOW 9)")
    bank_rejected: MoneyStr
    credit_used: MoneyStr
    confirmed_total: MoneyStr


class ReportTransferOut(Schema):
    payment_id: int
    number: str
    amount: MoneyStr
    bank: str
    reference: str
    age_days: int | None


class ApproverTotalOut(Schema):
    user: BillingUserRefOut | None
    amount: MoneyStr


class ReasonTotalOut(Schema):
    reason: BillingReasonOut | None
    code: str
    count: int
    amount: MoneyStr


class ReasonCountOut(Schema):
    reason: BillingReasonOut | None
    code: str
    count: int


class VoidedDraftOut(Schema):
    invoice_id: int
    amount: MoneyStr = Field(..., description="Gross total of the draft when it was voided")
    note: str


class PaidOutOut(Schema):
    document: str = Field(..., description="Number of the payment voucher")
    payee: str
    amount: MoneyStr = Field(..., description="Negative when the money was put back")


class HandoverOut(Schema):
    id: int
    number: str
    shift_id: int
    shift_number: str
    destination: HandoverDestinationCode
    to_shift_id: int | None
    to_shift_number: str | None
    to_user: BillingUserRefOut | None
    amount: MoneyStr
    bank_reference: str
    handed_by: BillingUserRefOut | None
    handed_at: datetime
    received_by: BillingUserRefOut | None
    received_at: datetime | None
    cancelled_by: BillingUserRefOut | None
    cancelled_at: datetime | None
    cancel_note: str
    note: str


class ShiftReportOut(Schema):
    """The shift report (FLOW 9, FEATURES 7.3): confirmed money apart from pending."""

    shift: ShiftOut
    frozen: bool = Field(..., description="Served from the snapshot taken at close")
    movements: MovementsOut
    expected_cash: MoneyStr
    counted_cash: MoneyStr | None
    variance: MoneyStr | None
    collection: CollectionOut
    pending: list[ReportTransferOut]
    confirmed_transfers: list[ReportTransferOut]
    late_reversals: MoneyStr = Field(..., description="Earlier shifts' transfers rejected here")
    late_confirmations: MoneyStr
    refunds_paid: MoneyStr
    refunds: list[ReasonTotalOut]
    discounts: list[ApproverTotalOut]
    credit_notes: MoneyStr
    cancellations: list[ReasonTotalOut]
    credit_from_cancellations: MoneyStr
    credit_unallocated: MoneyStr
    line_cancellations: list[ReasonCountOut] = Field(
        ..., description="Unbilled lines the shift's cashier cancelled during the shift (FLOW 4)"
    )
    voided_drafts: list[VoidedDraftOut] = Field(
        ..., description="Draft invoices the shift's cashier voided during the shift"
    )
    paid_out: list[PaidOutOut] = Field(
        ..., description="Vouchers paid from this drawer or put back into it (ADR 0036)"
    )
    handovers: list[HandoverOut]


class CurrentShiftOut(Schema):
    report: ShiftReportOut | None
    incoming_handovers: list[HandoverOut]


class ShiftOpenIn(Schema):
    opening_float: MoneyIn
    till: str | None = Field(None, max_length=20, description="Till code")
    note: str = Field("", max_length=500)


class ShiftCloseIn(Schema):
    counted: MoneyIn
    reason: str | None = Field(None, max_length=40, description="Variance reason code")
    note: str = Field("", max_length=1000)


class ShiftReviewIn(Schema):
    outcome: ReviewOutcomeCode = "approved"
    note: str = Field("", max_length=1000)


class ShiftListItemOut(Schema):
    shift: ShiftOut
    pending_count: int
    pending_amount: MoneyStr


# --- payments --------------------------------------------------------------------------------


class AllocationIn(Schema):
    invoice_id: int
    amount: MoneyIn


class OverrideIn(Schema):
    """Accept a reference already used for the bank (FEATURES 6.2): reason and a supervisor."""

    reason: str = Field(..., min_length=1, max_length=40)
    note: str = Field("", max_length=1000)
    approver: ApproverIn | None = Field(
        None, description="A supervisor's credentials; omit when the cashier may override"
    )


class PaymentIn(Schema):
    patient_id: int
    method: PaymentMethodCode
    amount: MoneyIn
    bank: str | None = Field(None, max_length=20, description="Bank code (transfer, QR, card)")
    reference: str = Field("", max_length=100)
    transfer_date: date | None = None
    sender_name: str = Field("", max_length=200)
    allocations: list[AllocationIn] | None = None
    auto: bool = Field(False, description="Allocate to the oldest open invoices")
    visit_id: int | None = Field(
        None, description="With auto: only this visit's open invoices (the visit at the desk)"
    )
    note: str = Field("", max_length=500)
    override: OverrideIn | None = None


class AllocateIn(Schema):
    allocations: list[AllocationIn] | None = None
    auto: bool = False
    visit_id: int | None = Field(None, description="With auto: only this visit's open invoices")


class AllocationOut(Schema):
    id: int
    invoice_id: int
    invoice_number: str | None
    kind: str
    amount: MoneyStr
    created_at: datetime


class PaymentOut(Schema):
    id: int
    number: str
    shift_id: int
    shift_number: str
    shift_status: str
    patient: BillingPatientSummaryOut
    method: PaymentMethodCode
    amount: MoneyStr
    bank: NameOut | None
    reference: str
    transfer_date: date | None
    sender_name: str
    verification: VerificationCode
    verified_by: BillingUserRefOut | None
    verified_at: datetime | None
    rejection_reason: BillingReasonOut | None
    rejection_note: str
    duplicate_override: bool
    duplicate_of_number: str | None
    override_by: BillingUserRefOut | None
    override_reason: BillingReasonOut | None
    override_note: str
    reversal_of_number: str | None
    reversal_number: str | None
    note: str
    created_by: BillingUserRefOut | None
    created_at: datetime
    age_days: int
    allocations: list[AllocationOut]
    unallocated: MoneyStr


class RejectionOut(Schema):
    payment: PaymentOut
    reversal: PaymentOut | None
    uncovered: MoneyStr


class TransferConfirmIn(Schema):
    note: str = Field(..., min_length=1, max_length=1000, description="What was checked")


class RejectIn(Schema):
    reason: str = Field(..., min_length=1, max_length=40)
    note: str = Field("", max_length=1000)


class ReceiptLineOut(Schema):
    description_ar: str
    description_en: str
    quantity: int
    patient_share: MoneyStr


class ReceiptInvoiceOut(Schema):
    id: int
    number: str | None
    amount: MoneyStr
    outstanding: MoneyStr
    lines: list[ReceiptLineOut]


ReceiptStandingCode = Literal["valid", "pending", "rejected", "reversed", "mismatch"]


class ReceiptCheckOut(Schema):
    """A printed receipt checked against the system (FEATURES 6.9, 15.1)."""

    standing: ReceiptStandingCode = Field(
        ...,
        description=(
            "valid; pending (transfer not yet confirmed by the bank); rejected (the transfer "
            "bounced); reversed; mismatch (the code's amount or day differs from the payment)"
        ),
    )
    code_amount: MoneyStr | None = Field(None, description="The amount the scanned code carries")
    code_day: date | None = None
    day: date
    payment: PaymentOut


class ReceiptOut(Schema):
    center: BillingCenterOut
    payment: PaymentOut
    invoices: list[ReceiptInvoiceOut]
    cashier: BillingUserRefOut | None
    verify_code: str = Field(
        ..., description="Printed under the QR; the staff check reads it (FEATURES 6.9)"
    )
    verify_token: str = Field(
        ...,
        description=(
            "The receipt's public check token: the QR opens /verify/<token>?r=<number> "
            "(FEATURES 15.1, ADR 0016)"
        ),
    )


# --- transfers queue -------------------------------------------------------------------------


class WaitingLineOut(Schema):
    """A service that starts only once this transfer is confirmed (ADR 0033)."""

    id: int
    service: ServiceRefOut
    kind: str
    quantity: int
    visit_id: int
    visit_number: str


class TransferOut(Schema):
    payment: PaymentOut
    cashier: BillingUserRefOut | None
    self_recorded: bool = Field(
        ..., description="The viewer took it or it is their shift's: another checker confirms it"
    )
    reject_needs_open_shift: bool = Field(
        ...,
        description="Its shift is closed and the viewer has no open shift to book the reversal",
    )
    waiting_lines: list[WaitingLineOut] = Field(
        ..., description="Services held back until it is confirmed; empty while the policy is off"
    )


# --- refunds ---------------------------------------------------------------------------------


class RefundRecipientIn(Schema):
    name: str = Field(..., min_length=1, max_length=200)
    bank_name: str = Field(..., min_length=1, max_length=100)
    account: str = Field(..., min_length=1, max_length=60, description="Account or wallet phone")
    explanation: str = Field(
        "", max_length=300, description="Whose account it is and why, when not the payer's"
    )


class RefundIn(Schema):
    credit_note_id: int
    patient_id: int | None = Field(None, description="Default: the credit note's patient")
    amount: MoneyIn
    reason: str = Field(..., min_length=1, max_length=40)
    note: str = Field("", max_length=1000)
    recipient: RefundRecipientIn | None = Field(
        None, description="Pay by bank transfer to this account; absent: in cash"
    )


class DecisionIn(Schema):
    note: str = Field("", max_length=1000)


class RefundMethodIn(Schema):
    recipient: RefundRecipientIn | None = Field(
        ..., description="By bank transfer to this account; null: in cash"
    )


class RefundSentIn(Schema):
    bank: str = Field(..., min_length=1, max_length=20)
    reference: str = Field(..., min_length=1, max_length=100)
    transfer_date: date | None = Field(None, description="Default: today")


class RefundNoteIn(Schema):
    note: str = Field(..., min_length=1, max_length=500)


class RefundRecipientOut(Schema):
    """Name, account and explanation only for those who approve or send refunds."""

    name: str | None
    bank_name: str
    account: str | None
    account_tail: str
    differs: bool = Field(..., description="Not in the name of whoever paid")
    differs_note: str | None


class RefundTransferOut(Schema):
    bank: NameOut | None
    reference: str
    transfer_date: date | None


class RefundReversalOut(Schema):
    reason: str
    at: datetime
    by: BillingUserRefOut | None


class RefundOut(Schema):
    id: int
    number: str
    patient: BillingPatientSummaryOut
    amount: MoneyStr
    method: RefundMethodCode
    credit_note_id: int | None
    credit_note_number: str | None
    reason: BillingReasonOut | None
    reason_note: str
    status: RefundStatusCode
    requested_by: BillingUserRefOut | None
    requested_at: datetime
    decided_by: BillingUserRefOut | None
    decided_at: datetime | None
    decision_note: str
    replaced: bool = Field(..., description="Refused because another request took its place")
    recipient: RefundRecipientOut | None
    sending_by: BillingUserRefOut | None
    sending_at: datetime | None
    transfer: RefundTransferOut | None
    reversal: RefundReversalOut | None = Field(..., description="The bank returned the transfer")
    shift_number: str | None
    paid_by: BillingUserRefOut | None
    paid_at: datetime | None


# --- handovers -------------------------------------------------------------------------------


class HandoverIn(Schema):
    amount: MoneyIn
    destination: HandoverDestinationCode
    to_shift_id: int | None = None
    to_user_id: int | None = None
    bank_reference: str = Field("", max_length=100)
    note: str = Field("", max_length=500)


class HandoverCancelIn(Schema):
    note: str = Field(..., min_length=1, max_length=500)


class OpenShiftRefOut(Schema):
    id: int
    number: str
    cashier: BillingUserRefOut
    opened_at: datetime


# --- bank statements (FEATURES 6.10, ADR 0034) ----------------------------------------------

DateOrderCode = Literal["dmy", "mdy"]
MatchListCode = Literal["ready", "review", "missing", "uncovered"]
MatchGradeCode = Literal["exact", "date_differs", "amount_differs", "weak", "several", "none"]


class StatementColumnsIn(Schema):
    """Column name per role (empty: not in the file). credit and debit, or amount."""

    date: str = Field("", max_length=100)
    credit: str = Field("", max_length=100)
    debit: str = Field("", max_length=100)
    amount: str = Field("", max_length=100)
    direction: str = Field("", max_length=100)
    reference: str = Field("", max_length=100)
    description: str = Field("", max_length=100)
    sender: str = Field("", max_length=100)
    date_order: str = Field("", max_length=3, description="dmy or mdy: how 03/04/2026 is read")

    def chosen(self) -> dict[str, str]:
        """The columns alone (the date order is its own argument of the service)."""
        return self.model_dump(exclude={"date_order"})


class StatementLoadIn(StatementColumnsIn):
    period_from: date = Field(..., description="First day the statement covers")
    period_to: date = Field(..., description="Last day the statement covers")


class StatementFileRowOut(Schema):
    row_no: int
    text: str


class StatementFileColumnOut(Schema):
    name: str
    samples: list[str]
    date_order: DateOrderCode | None = Field(
        ..., description="The day/month order the column's values prove, if they prove one"
    )


class StatementLayoutOut(Schema):
    columns: dict[str, str] = Field(..., description="Role to column name")
    date_order: DateOrderCode | None
    saved: bool = Field(..., description="Used before for this bank; else only a guess")


class StatementInspectOut(Schema):
    header_row: int
    rows: list[StatementFileRowOut] = Field(..., description="The first rows, to pick the header")
    columns: list[StatementFileColumnOut]
    layout: StatementLayoutOut


class StatementUnreadRowOut(Schema):
    row_no: int
    code: Literal[
        "NO_DATE",
        "DATE_UNREADABLE",
        "DATE_IN_FUTURE",
        "AMOUNT_UNREADABLE",
        "BOTH_WAYS",
        "DIRECTION_UNREADABLE",
        "FORMULA",
    ]


class StatementSampleOut(Schema):
    row_no: int
    booked_on: date
    amount: MoneyStr
    reference: str
    reference_damaged: bool
    description: str
    sender: str


class StatementPreviewOut(Schema):
    incoming_rows: int
    incoming_total: MoneyStr
    new_rows: int = Field(..., description="Incoming rows no loaded statement has yet")
    outgoing_rows: int
    unread_rows: list[StatementUnreadRowOut]
    without_reference: int = Field(..., description="Rows with neither reference nor description")
    damaged_references: int = Field(..., description="References Excel shortened: never matched")
    first_day: date | None
    last_day: date | None
    sample: list[StatementSampleOut]


class BankStatementOut(Schema):
    id: int
    bank: NameOut
    original_filename: str
    period_from: date
    period_to: date
    incoming_rows: int
    new_rows: int
    outgoing_rows: int
    unread_rows: list[StatementUnreadRowOut]
    loaded_by: BillingUserRefOut
    loaded_at: datetime
    confirmed_payments: int = Field(..., description="Payments confirmed with its deposits")
    removed_by: BillingUserRefOut | None
    removed_at: datetime | None
    remove_reason: str


class StatementRemoveIn(Schema):
    reason: str = Field(..., min_length=1, max_length=300)


class PeriodOut(Schema):
    period_from: date
    period_to: date


class StatementCountsOut(Schema):
    ready: int
    review: int
    missing: int
    uncovered: int
    unclaimed: int


class StatementOverviewOut(Schema):
    bank: NameOut
    covered: list[PeriodOut] = Field(..., description="Days the loaded statements speak for")
    unread_rows: int = Field(..., description="Rows of those statements that could not be read")
    counts: StatementCountsOut


class DepositPaymentHintOut(Schema):
    payment_id: int
    number: str
    verification: VerificationCode
    by: Literal["reference", "amount"]


class BankDepositOut(Schema):
    id: int
    booked_on: date
    amount: MoneyStr
    reference: str
    reference_damaged: bool
    description: str
    sender: str
    statement_id: int
    row_no: int


class MatchCandidateOut(BankDepositOut):
    reference_matches: bool
    amount_matches: bool
    days_apart: int


class StatementMatchOut(Schema):
    payment: PaymentOut
    grade: MatchGradeCode
    self_recorded: bool = Field(..., description="The viewer took it: another checker confirms")
    candidates: list[MatchCandidateOut]
    covered: PeriodOut | None = Field(
        ..., description="The covered period its day falls in; None: no statement covers it"
    )
    near_edge: bool = Field(
        ..., description="So near the period's end that the money may stand in the next statement"
    )


class UnclaimedDepositOut(BankDepositOut):
    payments: list[DepositPaymentHintOut] = Field(
        ...,
        description="Payments that may be its: a rejected one with its reference, or one of "
        "the same amount near its day",
    )


class DepositConfirmIn(Schema):
    payment_id: int
    note: str = Field(..., min_length=1, max_length=500)


class SelectionPairIn(Schema):
    payment_id: int
    deposit_id: int


class SelectionConfirmIn(Schema):
    items: list[SelectionPairIn] = Field(..., min_length=1, max_length=100)
    note: str = Field(..., min_length=1, max_length=500)


class SelectionResultOut(Schema):
    payment_id: int
    code: str | None = Field(..., description="None when confirmed, else why it was refused")


class SelectionOut(Schema):
    confirmed: int
    results: list[SelectionResultOut]
