"""Add the doctors' fee share accounts (ADR 0035): the expense and what is owed to doctors.

Two rows; nothing is posted to them until a center approves a doctor's statement. A frozen copy,
kept in step with ``apps.ledger.chart.CHART`` by ``apps/ledger/tests/test_models.py``.
"""

from django.db import migrations

ADDED = [
    ('DOCTOR_SHARE', 'نسب الأطباء', 'Doctor fee shares', 'expense', 'debit'),
    ('DOCTOR_PAYABLE', 'مستحقات الأطباء', 'Owed to doctors', 'liability', 'credit'),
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


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0006_doctor_share_postings"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
