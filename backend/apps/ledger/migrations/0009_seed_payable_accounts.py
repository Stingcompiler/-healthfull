"""Add the accounts of supplier debts and expenses (ADR 0036).

Four rows; nothing is posted to them until a center starts its supplier accounts or pays a
voucher. A frozen copy, kept in step with ``apps.ledger.chart.CHART`` by
``apps/ledger/tests/test_models.py``.
"""

from django.db import migrations

ADDED = [
    ("SUPPLIER_PAYABLE", "مستحقات الموردين", "Owed to suppliers", "liability", "credit"),
    (
        "STOCK_PURCHASES",
        "بضاعة مشتراة من الموردين",
        "Goods bought from suppliers",
        "asset",
        "debit",
    ),
    ("OPENING_BALANCE", "أرصدة افتتاحية", "Opening balances", "equity", "credit"),
    ("EXPENSE", "المصروفات", "Expenses paid", "expense", "debit"),
]


def seed(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    base = Account.objects.count()
    for order, (code, name_ar, name_en, kind, normal_balance) in enumerate(ADDED, start=base):
        Account.objects.get_or_create(
            code=code,
            defaults={
                "name_ar": name_ar,
                "name_en": name_en,
                "kind": kind,
                "normal_balance": normal_balance,
                "sort_order": order,
            },
        )


def unseed(apps, schema_editor):
    """Undone only while nothing was posted to them: a line that names one refuses it. The
    chart's own guard forbids deleting an account, so it stands aside for these rows; without
    this the kinds of the migration before could not be checked again."""
    schema_editor.execute("ALTER TABLE ledger_account DISABLE TRIGGER USER")
    apps.get_model("ledger", "Account").objects.filter(code__in=[row[0] for row in ADDED]).delete()
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    schema_editor.execute("ALTER TABLE ledger_account ENABLE TRIGGER USER")


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0008_supplier_and_expense_postings"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
