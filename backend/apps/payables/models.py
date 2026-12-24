"""Supplier accounts and payment vouchers (FEATURES 6.13, 8.16, ADR 0036).

Database backstops (the domain and services check first):

* ``SupplierEntry`` and ``SupplierMatch`` are append-only. An entry's sign and source follow its
  kind; a receipt makes one debt, of its own total and to its own supplier; goods sent back are
  never worth more than their receipt. A debt is never settled for more than it is and a credit
  never settles more than it is, even when two payments race (``match_within_open`` locks both).
* ``PaymentVoucher``: what was asked never changes; the status only moves forward and a paid or
  rejected voucher is final. Nobody approves their own voucher above the policy limit, nor one
  that pays them their own doctor statement. The vouchers of a statement never exceed what it
  owes. A paid voucher has its money (``payments.MoneyOut``) of the same amount and route.
* ``VoucherReversal`` undoes a paid voucher once, with a reason and an approver.
"""

from __future__ import annotations

from typing import ClassVar

import pgtrigger
from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.db import (
    append_only,
    choice_check,
    money_field,
    parent_must_be_editable,
    protect_when,
    track_history,
    truncate_guard,
)
from apps.core.models import SingletonModel
from apps.payments.models import MoneyRoute


@track_history()
class ExpenseCategory(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name_ar = models.CharField(max_length=120)
    name_en = models.CharField(max_length=120)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "expense category"
        verbose_name_plural = "expense categories"
        ordering: ClassVar[list[str]] = ["code"]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            pgtrigger.ReadOnly(name="category_code_readonly", fields=["code"]),
        ]

    def __str__(self) -> str:
        return self.name_en


class SupplierAccountsStart(SingletonModel):
    """The moment supplier accounts began, chosen by a person (ADR 0036).

    Goods received before it never made a debt by themselves: some were paid in cash. What was
    still owed then is entered per supplier as an opening balance.
    """

    started_at = models.DateTimeField()
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )

    class Meta(SingletonModel.Meta):
        verbose_name = "start of supplier accounts"
        triggers: ClassVar[list[pgtrigger.Trigger]] = [append_only(), truncate_guard()]

    def __str__(self) -> str:
        return f"{self.started_at:%Y-%m-%d}"


# --- vouchers ------------------------------------------------------------------------------


class VoucherKind(models.TextChoices):
    EXPENSE = "expense", "Expense"
    SUPPLIER = "supplier", "Supplier payment"
    DOCTOR = "doctor", "Doctor statement"


class VoucherStatus(models.TextChoices):
    REQUESTED = "requested", "Waiting for approval"
    APPROVED = "approved", "Approved, not paid yet"
    PAID = "paid", "Paid"
    REJECTED = "rejected", "Rejected"


#: Vouchers that still may take money, or did.
STANDING = [VoucherStatus.REQUESTED, VoucherStatus.APPROVED, VoucherStatus.PAID]

_VOUCHER_GUARD_SQL = """
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'requested' THEN
            RAISE EXCEPTION 'VOUCHER_TRANSITION: a voucher starts as requested';
        END IF;
    ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
        IF NOT ((OLD.status = 'requested' AND NEW.status IN ('approved', 'rejected'))
             OR (OLD.status = 'approved' AND NEW.status IN ('paid', 'rejected'))) THEN
            RAISE EXCEPTION 'VOUCHER_TRANSITION: voucher % cannot go from % to %',
                OLD.id, OLD.status, NEW.status;
        END IF;
        IF NEW.status = 'approved' THEN
            IF NEW.decided_by_id = NEW.requested_by_id AND EXISTS (
                SELECT 1 FROM core_policy p
                 WHERE NEW.amount > p.voucher_second_approval_above
            ) THEN
                RAISE EXCEPTION 'VOUCHER_SECOND_APPROVER: voucher % needs a second person',
                    OLD.id;
            END IF;
            IF NEW.kind = 'doctor' AND EXISTS (
                SELECT 1 FROM doctor_shares_doctorstatement s
                  JOIN core_doctorprofile d ON d.id = s.doctor_id
                 WHERE s.id = NEW.statement_id AND d.user_id = NEW.decided_by_id
            ) THEN
                RAISE EXCEPTION 'VOUCHER_OWN_PAYOUT: a doctor approves no payout to themselves';
            END IF;
        END IF;
        IF NEW.status = 'paid' AND NOT EXISTS (
            SELECT 1 FROM payments_moneyout m
             WHERE m.id = NEW.money_id AND m.kind = 'voucher' AND m.source_id = NEW.id
               AND m.amount = NEW.amount AND m.route = NEW.route AND m.reversal_of_id IS NULL
        ) THEN
            RAISE EXCEPTION 'VOUCHER_MONEY: voucher % has no money of its own', OLD.id;
        END IF;
    END IF;
    RETURN NEW;
"""

_STATEMENT_DUE_SQL = """
    PERFORM 1 FROM doctor_shares_doctorstatement s
     WHERE s.id = NEW.statement_id FOR NO KEY UPDATE;
    IF (SELECT COALESCE(SUM(v.amount), 0) FROM payables_paymentvoucher v
         WHERE v.statement_id = NEW.statement_id AND v.status <> 'rejected' AND NOT v.reversed)
       > (SELECT CASE WHEN s.status = 'approved' THEN GREATEST(s.net, 0) ELSE 0 END
            FROM doctor_shares_doctorstatement s WHERE s.id = NEW.statement_id) THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_OVERPAID: statement % is paid beyond its due',
            NEW.statement_id;
    END IF;
    RETURN NULL;
"""


@track_history()
class PaymentVoucher(models.Model):
    """Money the center pays out: asked for, approved, then paid (FEATURES 6.13).

    One thing per voucher: an expense of one category, one supplier (any of its debts, or an
    advance) or one doctor statement. ``route`` says where the money is to come from.
    """

    number = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=10, choices=VoucherKind.choices)
    status = models.CharField(
        max_length=10, choices=VoucherStatus.choices, default=VoucherStatus.REQUESTED
    )
    amount = money_field()
    route = models.CharField(max_length=10, choices=MoneyRoute.choices)
    category = models.ForeignKey(
        ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True, related_name="vouchers"
    )
    supplier = models.ForeignKey(
        "pharmacy.Supplier",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vouchers",
    )
    statement = models.ForeignKey(
        "doctor_shares.DoctorStatement",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vouchers",
    )
    payee = models.CharField(max_length=200, help_text="Who receives the money.")
    description = models.CharField(max_length=500, help_text="What it is for, and why.")
    document_no = models.CharField(
        max_length=60, blank=True, help_text="Number of the bill or receipt behind it."
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    money = models.OneToOneField(
        "payments.MoneyOut",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="voucher",
    )
    reversed = models.BooleanField(
        default=False, editable=False, help_text="Set by its reversal's own insert."
    )

    class Meta:
        verbose_name = "payment voucher"
        ordering: ClassVar[list[str]] = ["-requested_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", VoucherKind, "payables_voucher_kind_valid"),
            choice_check("status", VoucherStatus, "payables_voucher_status_valid"),
            choice_check("route", MoneyRoute, "payables_voucher_route_valid"),
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="payables_voucher_amount_positive"
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=VoucherKind.EXPENSE,
                    category__isnull=False,
                    supplier__isnull=True,
                    statement__isnull=True,
                )
                | Q(
                    kind=VoucherKind.SUPPLIER,
                    category__isnull=True,
                    supplier__isnull=False,
                    statement__isnull=True,
                )
                | Q(
                    kind=VoucherKind.DOCTOR,
                    category__isnull=True,
                    supplier__isnull=True,
                    statement__isnull=False,
                ),
                name="payables_voucher_pays_one_thing",
            ),
            models.CheckConstraint(
                condition=~Q(payee="") & ~Q(description=""),
                name="payables_voucher_documented",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=VoucherStatus.REQUESTED,
                    decided_by__isnull=True,
                    decided_at__isnull=True,
                )
                | (
                    ~Q(status=VoucherStatus.REQUESTED)
                    & Q(decided_by__isnull=False, decided_at__isnull=False)
                ),
                name="payables_voucher_decision_documented",
            ),
            models.CheckConstraint(
                condition=~Q(status=VoucherStatus.REJECTED) | ~Q(decision_note=""),
                name="payables_voucher_rejection_has_reason",
            ),
            models.CheckConstraint(
                condition=Q(status=VoucherStatus.PAID, money__isnull=False)
                | (~Q(status=VoucherStatus.PAID) & Q(money__isnull=True, reversed=False)),
                name="payables_voucher_paid_with_money",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["status", "-requested_at"], name="payables_voucher_status_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            pgtrigger.ReadOnly(
                name="voucher_request_readonly",
                fields=[
                    "number",
                    "kind",
                    "amount",
                    "route",
                    "category",
                    "supplier",
                    "statement",
                    "payee",
                    "description",
                    "document_no",
                    "requested_by",
                    "requested_at",
                ],
            ),
            protect_when(
                "voucher_no_delete",
                code="VOUCHER_FINAL",
                message="vouchers are never deleted",
                operation=pgtrigger.Delete,
            ),
            pgtrigger.Trigger(
                name="voucher_final",
                when=pgtrigger.Before,
                operation=pgtrigger.Update,
                condition=pgtrigger.Q(old__status__in=["paid", "rejected"]),
                func="""
                    -- Only its reversal's own insert (voucher_reversed) marks a paid voucher.
                    IF pg_trigger_depth() < 2 OR OLD.reversed OR NOT NEW.reversed
                       OR (to_jsonb(NEW) - 'reversed') IS DISTINCT FROM
                          (to_jsonb(OLD) - 'reversed') THEN
                        RAISE EXCEPTION
                            'VOUCHER_FINAL: voucher % never changes; reverse it', OLD.id;
                    END IF;
                    RETURN NEW;
                """,
            ),
            pgtrigger.Trigger(
                name="voucher_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert | pgtrigger.Update,
                func=_VOUCHER_GUARD_SQL,
            ),
            pgtrigger.Trigger(
                name="voucher_statement_due",
                when=pgtrigger.After,
                operation=pgtrigger.Insert | pgtrigger.Update,
                condition=pgtrigger.Q(new__statement__isnull=False),
                func=_STATEMENT_DUE_SQL,
            ),
        ]

    def __str__(self) -> str:
        return self.number


class VoucherReversal(models.Model):
    """A paid voucher was wrong and its money came back (``money``, a negative ``MoneyOut``)."""

    voucher = models.OneToOneField(
        PaymentVoucher, on_delete=models.PROTECT, related_name="reversal"
    )
    reason = models.CharField(max_length=500)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(auto_now_add=True)
    money = models.OneToOneField(
        "payments.MoneyOut", on_delete=models.PROTECT, related_name="voucher_reversal"
    )

    class Meta:
        verbose_name = "voucher reversal"
        ordering: ClassVar[list[str]] = ["-approved_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~Q(reason=""), name="payables_voucherreversal_has_reason"
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            append_only(),
            truncate_guard(),
            pgtrigger.Trigger(
                name="voucher_reversed",
                when=pgtrigger.After,
                operation=pgtrigger.Insert,
                func="""
                    UPDATE payables_paymentvoucher v SET reversed = true
                      FROM payments_moneyout m
                     WHERE v.id = NEW.voucher_id AND v.status = 'paid'
                       AND m.id = NEW.money_id AND m.reversal_of_id = v.money_id;
                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'VOUCHER_MONEY: the money does not undo voucher %',
                            NEW.voucher_id;
                    END IF;
                    RETURN NULL;
                """,
            ),
        ]

    def __str__(self) -> str:
        return f"reversal of {self.voucher_id}"


# --- a supplier's account -------------------------------------------------------------------


class EntryKind(models.TextChoices):
    OPENING = "opening", "Opening balance"
    RECEIPT = "receipt", "Goods received"
    RETURN = "return", "Goods sent back"
    PAYMENT = "payment", "Payment"
    REVERSAL = "reversal", "Correction"


_ENTRY_GUARD_SQL = """
    IF NEW.kind = 'receipt' AND NOT EXISTS (
        SELECT 1 FROM pharmacy_goodsreceipt r
         WHERE r.id = NEW.receipt_id AND r.status = 'posted'
           AND r.supplier_id = NEW.supplier_id AND r.total_cost = NEW.amount
    ) THEN
        RAISE EXCEPTION 'SUPPLIER_ENTRY_INVALID: not the debt of receipt %', NEW.receipt_id;
    END IF;
    IF NEW.kind = 'return' THEN
        PERFORM 1 FROM pharmacy_goodsreceipt r WHERE r.id = NEW.receipt_id FOR NO KEY UPDATE;
        IF NOT EXISTS (
            SELECT 1 FROM pharmacy_goodsreceipt r
             WHERE r.id = NEW.receipt_id AND r.supplier_id = NEW.supplier_id
               AND r.total_cost + NEW.amount + (
                   SELECT COALESCE(SUM(e.amount), 0) FROM payables_supplierentry e
                    WHERE e.receipt_id = r.id AND e.kind = 'return') >= 0
        ) THEN
            RAISE EXCEPTION 'RETURN_EXCEEDS_RECEIPT: more than receipt % brought', NEW.receipt_id;
        END IF;
    END IF;
    IF NEW.kind = 'payment' AND NOT EXISTS (
        SELECT 1 FROM payables_paymentvoucher v JOIN payments_moneyout m ON m.id = v.money_id
         WHERE v.id = NEW.voucher_id AND v.supplier_id = NEW.supplier_id
           AND m.amount = -NEW.amount
    ) THEN
        RAISE EXCEPTION 'SUPPLIER_ENTRY_INVALID: not the payment of voucher %', NEW.voucher_id;
    END IF;
    IF NEW.kind = 'reversal' AND NOT EXISTS (
        SELECT 1 FROM payables_supplierentry e
         WHERE e.id = NEW.reversal_of_id AND e.kind IN ('opening', 'payment')
           AND e.supplier_id = NEW.supplier_id AND e.amount = -NEW.amount
    ) THEN
        RAISE EXCEPTION 'SUPPLIER_ENTRY_INVALID: it does not undo entry %', NEW.reversal_of_id;
    END IF;
    RETURN NEW;
"""


class SupplierEntry(models.Model):
    """One line of a supplier's account. Positive: the center owes more; negative: less.

    The sum of a supplier's entries is what the center owes it (below zero: the supplier holds
    an advance), and equals its ``SUPPLIER_PAYABLE`` balance in the ledger.
    """

    supplier = models.ForeignKey(
        "pharmacy.Supplier", on_delete=models.PROTECT, related_name="account_entries"
    )
    kind = models.CharField(max_length=10, choices=EntryKind.choices)
    amount = money_field(help_text="Signed.")
    dated = models.DateField(help_text="The day the age of a debt counts from.")
    receipt = models.ForeignKey(
        "pharmacy.GoodsReceipt",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="supplier_entries",
    )
    adjustment = models.OneToOneField(
        "pharmacy.StockAdjustment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="supplier_entry",
    )
    voucher = models.OneToOneField(
        PaymentVoucher,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="supplier_entry",
    )
    reversal_of = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversal"
    )
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "supplier account entry"
        verbose_name_plural = "supplier account entries"
        ordering: ClassVar[list[str]] = ["dated", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", EntryKind, "payables_entry_kind_valid"),
            models.CheckConstraint(
                condition=Q(kind=EntryKind.RECEIPT, amount__gt=0)
                | Q(kind__in=[EntryKind.RETURN, EntryKind.PAYMENT], amount__lt=0)
                | (Q(kind__in=[EntryKind.OPENING, EntryKind.REVERSAL]) & ~Q(amount=0)),
                name="payables_entry_amount_sign",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=EntryKind.OPENING,
                    receipt__isnull=True,
                    adjustment__isnull=True,
                    voucher__isnull=True,
                    reversal_of__isnull=True,
                )
                | Q(
                    kind=EntryKind.RECEIPT,
                    receipt__isnull=False,
                    adjustment__isnull=True,
                    voucher__isnull=True,
                    reversal_of__isnull=True,
                )
                | Q(
                    kind=EntryKind.RETURN,
                    receipt__isnull=False,
                    adjustment__isnull=False,
                    voucher__isnull=True,
                    reversal_of__isnull=True,
                )
                | Q(
                    kind=EntryKind.PAYMENT,
                    receipt__isnull=True,
                    adjustment__isnull=True,
                    voucher__isnull=False,
                    reversal_of__isnull=True,
                )
                | (
                    Q(
                        kind=EntryKind.REVERSAL,
                        receipt__isnull=True,
                        adjustment__isnull=True,
                        voucher__isnull=True,
                        reversal_of__isnull=False,
                    )
                    & ~Q(note="")
                ),
                name="payables_entry_source_matches_kind",
            ),
            models.UniqueConstraint(
                fields=["receipt"],
                condition=Q(kind=EntryKind.RECEIPT),
                name="payables_entry_receipt_once",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["supplier", "dated", "id"], name="payables_entry_supplier_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            append_only(),
            truncate_guard(),
            pgtrigger.Trigger(
                name="entry_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                func=_ENTRY_GUARD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount}"


_MATCH_GUARD_SQL = """
    PERFORM 1 FROM payables_supplierentry e
     WHERE e.id IN (NEW.debt_id, NEW.credit_id) ORDER BY e.id FOR NO KEY UPDATE;
    SELECT * INTO debt FROM payables_supplierentry WHERE id = NEW.debt_id;
    SELECT * INTO credit FROM payables_supplierentry WHERE id = NEW.credit_id;
    IF debt.supplier_id <> credit.supplier_id OR debt.amount <= 0 OR credit.amount >= 0 THEN
        RAISE EXCEPTION 'SUPPLIER_ENTRY_INVALID: entries % and % do not match', debt.id, credit.id;
    END IF;
    SELECT COALESCE(SUM(m.amount), 0) + NEW.amount INTO settled
      FROM payables_suppliermatch m WHERE m.debt_id = debt.id;
    IF settled < 0 OR settled > debt.amount THEN
        RAISE EXCEPTION 'SUPPLIER_DEBT_OVERPAID: % settled of debt %', settled, debt.id;
    END IF;
    SELECT COALESCE(SUM(m.amount), 0) + NEW.amount INTO settled
      FROM payables_suppliermatch m WHERE m.credit_id = credit.id;
    IF settled < 0 OR settled > -credit.amount THEN
        RAISE EXCEPTION 'SUPPLIER_CREDIT_OVERUSED: % used of credit %', settled, credit.id;
    END IF;
    RETURN NEW;
"""


class SupplierMatch(models.Model):
    """Part of a debt settled by a payment, goods sent back or a correction. A negative row
    takes back an earlier match when its payment is reversed."""

    debt = models.ForeignKey(SupplierEntry, on_delete=models.PROTECT, related_name="settled_by")
    credit = models.ForeignKey(SupplierEntry, on_delete=models.PROTECT, related_name="settles")
    amount = money_field(help_text="Signed.")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "supplier account match"
        verbose_name_plural = "supplier account matches"
        ordering: ClassVar[list[str]] = ["id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=~Q(amount=0), name="payables_match_non_zero"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            append_only(),
            truncate_guard(),
            pgtrigger.Trigger(
                name="match_within_open",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                declare=[
                    ("debt", "payables_supplierentry%ROWTYPE"),
                    ("credit", "payables_supplierentry%ROWTYPE"),
                    ("settled", "NUMERIC"),
                ],
                func=_MATCH_GUARD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.amount} of {self.debt_id} by {self.credit_id}"


class VoucherBill(models.Model):
    """A debt a supplier voucher settles, chosen when it was asked for. While the voucher waits
    the amount is kept for it, so two vouchers never promise the same debt twice."""

    voucher = models.ForeignKey(PaymentVoucher, on_delete=models.PROTECT, related_name="bills")
    debt = models.ForeignKey(SupplierEntry, on_delete=models.PROTECT, related_name="planned")
    amount = money_field()

    class Meta:
        verbose_name = "voucher bill"
        ordering: ClassVar[list[str]] = ["voucher", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payables_bill_positive"),
            models.UniqueConstraint(
                fields=["voucher", "debt"], name="payables_bill_once_per_voucher"
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            append_only(),
            truncate_guard(),
            parent_must_be_editable(
                "bill_needs_open_voucher",
                code="VOUCHER_FINAL",
                parent_table="payables_paymentvoucher",
                fk_column="voucher_id",
                editable_condition="p.status = 'requested'",
                operation=pgtrigger.Insert,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.amount} of {self.debt_id}"
