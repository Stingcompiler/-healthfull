from __future__ import annotations

from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin
from apps.doctor_shares.models import DoctorStatement, PerformedBy, ShareRule, StatementLine


@admin.register(ShareRule)
class ShareRuleAdmin(ReadOnlyAdmin[ShareRule]):
    list_display = (
        "doctor",
        "service_kind",
        "service",
        "method",
        "percent",
        "amount",
        "basis",
        "starts_on",
        "ends_on",
    )
    list_filter = ("service_kind", "basis", "method")


@admin.register(PerformedBy)
class PerformedByAdmin(ReadOnlyAdmin[PerformedBy]):
    list_display = ("service_line", "doctor", "recorded_by", "recorded_at")


@admin.register(DoctorStatement)
class DoctorStatementAdmin(ReadOnlyAdmin[DoctorStatement]):
    list_display = ("number", "doctor", "period_start", "status", "lines_total", "net")
    list_filter = ("status", "period_start")
    search_fields = ("number",)


@admin.register(StatementLine)
class StatementLineAdmin(ReadOnlyAdmin[StatementLine]):
    list_display = ("statement", "line_no", "service_line", "sequence", "share", "frozen")
