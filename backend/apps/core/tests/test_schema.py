"""Cross-app schema guarantees: history tracking, protection triggers, admin coverage."""

from __future__ import annotations

from typing import Any

import pytest
from django.apps import apps
from django.contrib import admin
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

MODULE_APPS = [
    "core",
    "catalog",
    "patients",
    "visits",
    "orders",
    "clinical",
    "billing",
    "payments",
    "ledger",
    "pharmacy",
    "lab",
    "claims",
    "payables",
    "portal",
    "imports",
    "ops",
]

#: Rows that never change once written: protected by an append-only trigger, so no history.
APPEND_ONLY = {
    ("core", "AuthEvent"),
    ("patients", "PatientMerge"),
    ("payments", "ShiftReview"),
    ("payments", "Allocation"),
    ("payments", "BankMatch"),
    ("payments", "MoneyOut"),
    ("payments", "RefundRecipient"),
    ("payments", "RefundReversal"),
    ("payables", "SupplierAccountsStart"),
    ("payables", "VoucherReversal"),
    ("payables", "VoucherBill"),
    ("payables", "SupplierEntry"),
    ("payables", "SupplierMatch"),
    ("ledger", "JournalEntry"),
    ("ledger", "JournalLine"),
    ("pharmacy", "StockMove"),
    ("pharmacy", "Dispense"),
    ("pharmacy", "DispenseLine"),
    ("pharmacy", "DispenseReturn"),
    ("pharmacy", "BatchHold"),
    ("pharmacy", "BatchHoldRelease"),
    ("pharmacy", "TemperatureReading"),
    ("pharmacy", "TemperatureReview"),
    ("claims", "PayerPaymentAllocation"),
    ("clinical", "AllergyOverride"),
}

#: Mutable but deliberately untracked (documented reason in each model's docstring/comment).
#: Reviewed for the public site Phase 2 (ADR 0029 H): CenterMedia, CenterFaq and Testimonial are
#: user-visible content, so they are tracked and deliberately NOT listed here.
UNTRACKED = {
    ("core", "Sequence"),  # counters; documents carry their numbers
    ("core", "Notification"),
    ("ops", "IntegrityRun"),  # a log of read-only checks, written once by the command
    ("core", "LoginThrottle"),
    ("pharmacy", "StockBalance"),  # projection of StockMove, written only by its trigger
    ("imports", "ImportRow"),  # bulk staging rows of a tracked ImportJob
    # Rows of a tracked BankStatement; they never change, and their history would be one more
    # copy of other people's names (ADR 0034).
    ("payments", "BankDeposit"),
    ("payments", "BankStatementRow"),
    # Patient portal (ADR 0016): abuse counters like LoginThrottle; session rows are the sign-in
    # record themselves (touched on use), with sign-in and sign-out in append-only PortalEvent.
    ("portal", "PortalThrottle"),
    ("portal", "PortalSession"),
    # Guest booking (ADR 0029 D, F): guest sessions like PortalSession (sign-in and sign-out
    # are PortalEvent rows); the stored answers of idempotent POSTs and spent proof-of-work
    # challenges are short-lived bookkeeping deleted by maintenance. GuestBookingAccess is
    # tracked (without its PIN hash).
    ("portal", "GuestSession"),
    ("portal", "IdempotentRequest"),
    ("portal", "UsedChallenge"),
}

#: (table, trigger name) that ARCHITECTURE 4.9 and invariants 1, 3, 5 rely on.
PROTECTION_TRIGGERS = [
    ("billing_invoice", "invoice_frozen"),
    ("billing_invoice", "invoice_consistent"),
    ("billing_invoiceline", "line_frozen"),
    ("billing_invoiceline", "line_needs_draft_invoice"),
    ("billing_creditnote", "credit_note_frozen"),
    ("billing_creditnote", "credit_note_consistent"),
    ("billing_creditnoteline", "line_frozen"),
    ("payments_shift", "shift_closed"),
    ("payments_payment", "shift_must_be_open"),
    ("payments_payment", "payment_money_readonly"),
    ("payments_payment", "payment_no_delete"),
    ("payments_refund", "shift_must_be_open"),
    ("payments_cashhandover", "shift_must_be_open"),
    ("payments_allocation", "append_only"),
    ("ledger_journalentry", "append_only"),
    ("ledger_journalentry", "entry_balanced"),
    ("ledger_journalline", "append_only"),
    ("ledger_journalline", "line_entry_balanced"),
    ("pharmacy_stockmove", "append_only"),
    ("pharmacy_stockmove", "stock_balance"),
    ("lab_resultversion", "result_version_guard"),
    ("lab_resultvalue", "value_needs_draft_version"),
    ("orders_serviceline", "line_guard"),
    # Phase 1 review fixes: a line never moves to another document (invariant 2) ...
    ("billing_invoiceline", "line_parent_fixed"),
    ("billing_creditnoteline", "line_parent_fixed"),
    # ... nothing is booked into a closed shift and its handovers never change (invariant 3)
    ("payments_allocation", "shift_must_be_open"),
    ("ledger_journalentry", "shift_must_be_open"),
    ("ledger_journalline", "shift_must_be_open"),
    ("payments_cashhandover", "handover_guard"),
    # ... decisions stay recorded (invariant 4) ...
    ("payments_payment", "payment_verification_forward"),
    ("payments_refund", "refund_request_readonly"),
    ("payments_refund", "refund_forward"),
    ("orders_performauthorization", "authorization_guard"),
    ("claims_claimline", "claim_line_guard"),
    # ... one bank deposit confirms one payment, for good (ADR 0034) ...
    ("payments_bankdeposit", "deposit_readonly"),
    ("payments_bankmatch", "append_only"),
    ("payments_bankmatch", "bank_match_guard"),
    ("payments_bankstatement", "statement_no_delete"),
    # ... money out and what suppliers are owed never change; a debt is never overpaid (ADR 0036)
    ("payments_moneyout", "money_out_guard"),
    ("payments_moneyout", "shift_must_be_open"),
    ("payables_paymentvoucher", "voucher_request_readonly"),
    ("payables_paymentvoucher", "voucher_final"),
    ("payables_paymentvoucher", "voucher_guard"),
    ("payables_paymentvoucher", "voucher_statement_due"),
    ("payables_supplierentry", "append_only"),
    ("payables_supplierentry", "entry_guard"),
    ("payables_suppliermatch", "append_only"),
    ("payables_suppliermatch", "match_within_open"),
    # ... a refund by transfer has its own money, and is returned once (ADR 0038)
    ("payments_refund", "refund_money"),
    ("payments_refundrecipient", "append_only"),
    ("payments_refundreversal", "append_only"),
    ("payments_refundreversal", "refund_reversal_money"),
    # ... stock leaves only for paid or authorized, still billed units (invariants 1 and 5)
    ("pharmacy_dispenseline", "dispense_line_eligible"),
    # ... frozen prices keep their version (invariant 6) ...
    ("catalog_pricelistversion", "version_guard"),
    ("catalog_priceitem", "item_guard"),
    # ... and protected tables are never truncated by the application role.
    ("billing_invoice", "truncate_guard"),
    ("payments_payment", "truncate_guard"),
    ("payments_allocation", "truncate_guard"),
    ("payments_bankmatch", "truncate_guard"),
    ("payments_moneyout", "truncate_guard"),
    ("payments_refundrecipient", "truncate_guard"),
    ("payments_refundreversal", "truncate_guard"),
    ("payables_supplierentry", "truncate_guard"),
    ("ledger_journalline", "truncate_guard"),
    ("pharmacy_stockmove", "truncate_guard"),
    # ... a batch on hold is not given, and only another person releases it (ADR 0037) ...
    ("pharmacy_stockmove", "batch_not_on_hold"),
    ("pharmacy_batchhold", "append_only"),
    ("pharmacy_batchhold", "hold_guard"),
    ("pharmacy_batchholdrelease", "append_only"),
    ("pharmacy_batchholdrelease", "release_second_person"),
    # ... a temperature reading and what was decided about it stay as written ...
    ("pharmacy_temperaturereading", "append_only"),
    ("pharmacy_temperaturereading", "correction_same_point"),
    ("pharmacy_temperaturereview", "append_only"),
    ("orders_serviceline", "truncate_guard"),
]


def _module_models() -> list[Any]:
    return [
        m
        for label in MODULE_APPS
        for m in apps.get_app_config(label).get_models()
        if not m.__name__.endswith("Event") and m._meta.app_label == label
    ]


def test_every_mutable_model_is_history_tracked() -> None:
    missing = []
    for model in _module_models():
        key = (model._meta.app_label, model.__name__)
        has_event = any(
            m.__name__ == f"{model.__name__}Event" for m in apps.get_app_config(key[0]).get_models()
        )
        if key in APPEND_ONLY:
            assert not has_event, f"{key} is append-only and must not be tracked"
        elif key not in UNTRACKED and not model._meta.auto_created and not has_event:
            missing.append(key)
    assert missing == []


def test_protection_triggers_are_installed() -> None:
    from apps.core.tests.builders import sql

    installed = {
        (table, name)
        for table, name in sql(
            "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE NOT t.tgisinternal AND t.tgname LIKE 'pgtrigger_%%'"
        )
    }
    found = {
        (table, name.removeprefix("pgtrigger_").rsplit("_", 1)[0]) for table, name in installed
    }
    assert [t for t in PROTECTION_TRIGGERS if t not in found] == []


#: Phase 0 models edited elsewhere: role links and overrides as inlines of User and Role,
#: login throttles only through login bookkeeping and the audited unlock action (ADR 0005).
#: Bank statement rows hold other people's names: only behind payments.bank_statements (ADR 0034).
ADMIN_EXEMPT = {
    "core.UserRole",
    "core.RolePermission",
    "core.LoginThrottle",
    "payments.BankDeposit",
    "payments.BankStatementRow",
    "payments.RefundRecipient",  # a stranger's name and account (ADR 0038)
}


def test_every_model_is_registered_in_admin() -> None:
    registered = set(admin.site._registry)
    missing = [
        f"{m._meta.app_label}.{m.__name__}"
        for m in _module_models()
        if m not in registered and not m._meta.auto_created
    ]
    assert sorted(set(missing) - ADMIN_EXEMPT) == []


@pytest.fixture
def superuser_client(make_user: Any) -> Client:
    client = Client()
    client.force_login(make_user("schema_root", is_superuser=True, is_staff=True))
    return client


def test_every_changelist_and_add_page_renders(superuser_client: Client) -> None:
    for model in _module_models():
        if model not in admin.site._registry:
            continue
        info = (model._meta.app_label, model._meta.model_name)
        url = reverse("admin:{}_{}_changelist".format(*info))
        assert superuser_client.get(url).status_code == 200, url
        add = superuser_client.get(reverse("admin:{}_{}_add".format(*info)))
        assert add.status_code in (200, 403), url


def test_protected_documents_are_read_only_in_admin(superuser_client: Client) -> None:
    from apps.core.tests import builders as b

    inv = b.approved_invoice()
    sh = b.close_shift(b.shift())
    for obj in (inv, sh, inv.lines.get()):
        url = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])
        assert superuser_client.get(url).status_code == 200
        assert superuser_client.post(url, {}).status_code == 403
        add = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_add")
        assert superuser_client.get(add).status_code == 403
