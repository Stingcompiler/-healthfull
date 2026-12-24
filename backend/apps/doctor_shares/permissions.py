"""Permission codes of the ``doctor_shares`` app (ADR 0035). Imported by ``AppConfig.ready``.

No doctor holds any of them by default. ``doctor_shares.view_own`` is the one a center may give
its doctors: it opens their own approved statements and nothing else. ``RolePermission`` rows
override these defaults per role.
"""

from __future__ import annotations

from apps.core.permissions import register_permission
from apps.core.roles import ACCOUNTANT, ADMIN, MANAGER

register_permission(
    "doctor_shares.view",
    label_ar="عرض نسب الأطباء وكشوفها",
    label_en="View doctor shares and statements",
    default_roles={ACCOUNTANT, MANAGER, ADMIN},
)

register_permission(
    "doctor_shares.manage_rules",
    label_ar="تحديد نسب الأطباء",
    label_en="Set the doctors' share rules",
    default_roles={MANAGER, ADMIN},
)

register_permission(
    "doctor_shares.prepare",
    label_ar="إعداد كشوف الأطباء وتحديد الطبيب المنفذ",
    label_en="Prepare doctor statements and name the performing doctor",
    default_roles={ACCOUNTANT, MANAGER, ADMIN},
)

register_permission(
    "doctor_shares.approve",
    label_ar="اعتماد كشوف الأطباء",
    label_en="Approve doctor statements",
    default_roles={MANAGER, ADMIN},
)

register_permission(
    "doctor_shares.view_own",
    label_ar="عرض الطبيب لكشوفه المعتمدة فقط",
    label_en="A doctor views their own approved statements",
    # Off for doctors until the center turns it on; the administrator holds every code.
    default_roles={ADMIN},
)
