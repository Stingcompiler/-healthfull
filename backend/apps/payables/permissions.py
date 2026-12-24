"""Permission codes of the ``payables`` app (ADR 0036). Imported by ``AppConfig.ready``.

Doctors hold none of them. A cashier holds only ``payables.pay_from_drawer``: they see the
drawer payouts waiting to be paid and the ones they asked for or made, nothing else.
"""

from __future__ import annotations

from apps.core.permissions import register_permission
from apps.core.roles import ACCOUNTANT, ADMIN, CASHIER, CASHIER_SUPERVISOR, MANAGER

register_permission(
    "payables.view",
    label_ar="عرض ديون الموردين والمصروفات وسندات الصرف",
    label_en="View supplier debts, expenses and payment vouchers",
    default_roles={ACCOUNTANT, MANAGER, ADMIN},
)

register_permission(
    "payables.record",
    label_ar="طلب سندات الصرف ودفعها من الخزنة أو البنك وتسجيل الأرصدة الافتتاحية",
    label_en="Request vouchers, pay them from the safe or bank, enter opening balances",
    default_roles={ACCOUNTANT, MANAGER, ADMIN},
)

register_permission(
    "payables.approve",
    label_ar="اعتماد سندات الصرف وعكسها",
    label_en="Approve and reverse payment vouchers",
    default_roles={MANAGER, ADMIN},
)

register_permission(
    "payables.manage",
    label_ar="بدء حسابات الموردين وإدارة بنود المصروفات",
    label_en="Start supplier accounts and manage expense categories",
    default_roles={MANAGER, ADMIN},
)

register_permission(
    "payables.pay_from_drawer",
    label_ar="طلب مصروف من الدرج وصرف السندات المعتمدة منه",
    label_en="Ask for an expense from the drawer and pay approved vouchers from it",
    default_roles={CASHIER, CASHIER_SUPERVISOR, ADMIN},
)
