"""The expense categories a new center starts with. The seed migration holds a frozen copy."""

from __future__ import annotations

#: (code, Arabic name, English name)
EXPENSE_CATEGORIES: tuple[tuple[str, str, str], ...] = (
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
)
