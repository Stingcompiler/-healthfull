"""The expense categories a center starts with (ADR 0036). Managers rename, add and switch off.

A frozen copy of ``apps.payables.categories.EXPENSE_CATEGORIES`` (a test keeps them equal).
"""

from django.db import migrations

EXPENSE_CATEGORIES = [
    ("SALARIES", "المرتبات والأجور", "Salaries and wages"),
    ("RENT", "الإيجار", "Rent"),
    ("ELECTRICITY", "الكهرباء", "Electricity"),
    ("GENERATOR", "وقود المولد وصيانته", "Generator fuel and service"),
    ("WATER", "المياه", "Water"),
    ("MAINTENANCE", "الصيانة والإصلاح", "Maintenance and repairs"),
    ("CLEANING", "النظافة والنفايات الطبية", "Cleaning and medical waste"),
    ("SUPPLIES", "القرطاسية والمستلزمات المكتبية", "Stationery and office supplies"),
    ("TRANSPORT", "الترحيل والمواصلات", "Transport"),
    ("PHONE_INTERNET", "الهاتف والإنترنت", "Phone and internet"),
    ("GOVERNMENT", "الرسوم الحكومية والتراخيص", "Government fees and licences"),
    ("BANK_CHARGES", "رسوم البنوك والتحويل", "Bank and transfer charges"),
    ("HOSPITALITY", "الضيافة", "Hospitality"),
    ("OTHER", "مصروفات أخرى", "Other expenses"),
]


def seed(apps, schema_editor):
    ExpenseCategory = apps.get_model("payables", "ExpenseCategory")
    for code, name_ar, name_en in EXPENSE_CATEGORIES:
        ExpenseCategory.objects.get_or_create(
            code=code, defaults={"name_ar": name_ar, "name_en": name_en}
        )


class Migration(migrations.Migration):
    dependencies = [
        ("payables", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
