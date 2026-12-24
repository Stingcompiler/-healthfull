"""Read side of the doctor share screens (FEATURES 5.14, 12.12): plain JSON for
``/api/doctor_shares``. Amounts come from the stored statements and the ledger; nothing here
works out a share (``apps.doctor_shares.engine`` does)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import Count, Q, QuerySet, Sum
from django.utils import timezone

from api.pagination import paginate
from apps.catalog.models import Service
from apps.core.models import CenterProfile, DoctorProfile, User
from apps.doctor_shares import engine
from apps.doctor_shares.models import (
    DoctorStatement,
    ShareRule,
    StatementLine,
    StatementStatus,
)
from apps.ledger import services as ledger
from apps.orders.models import ServiceLine
from domain import doctor_share as ds
from domain.money import ZERO

__all__ = [
    "full_lines",
    "line_rows",
    "month",
    "options",
    "own_statement",
    "own_statement_lines",
    "own_statements",
    "rules",
    "statement",
    "statement_lines",
    "unassigned_page",
]


def _m(value: Decimal | None) -> str:
    return f"{value or ZERO:.2f}"


def _user(user: User | None) -> dict[str, Any] | None:
    if user is None:
        return None
    return {
        "id": user.pk,
        "username": user.username,
        "full_name_ar": user.full_name_ar,
        "full_name_en": user.full_name_en,
    }


def _doctor(doctor: DoctorProfile) -> dict[str, Any]:
    user = doctor.user
    return {
        "id": doctor.pk,
        "name_ar": user.full_name_ar or user.username,
        "name_en": user.full_name_en or user.username,
        "department_ar": doctor.department.name_ar,
        "department_en": doctor.department.name_en,
        "active": doctor.active and user.is_active,
    }


def _service(service: Service) -> dict[str, Any]:
    return {
        "id": service.pk,
        "code": service.code,
        "name_ar": service.name_ar,
        "name_en": service.name_en,
        "kind": service.kind,
    }


def _doctors() -> QuerySet[DoctorProfile]:
    return DoctorProfile.objects.select_related("user", "department").order_by(
        "user__full_name_ar", "user__username"
    )


# --- rules -----------------------------------------------------------------------------------


def options() -> dict[str, Any]:
    """The doctors and services a rule or an assignment may name."""
    services = Service.objects.filter(kind__in=sorted(ds.SHARE_KINDS), active=True)
    return {
        "doctors": [_doctor(d) for d in _doctors()],
        "services": [_service(s) for s in services.order_by("kind", "code")],
    }


def _terms(rule: ShareRule) -> dict[str, Any]:
    return {
        "method": rule.method,
        "percent": None if rule.percent is None else _m(rule.percent),
        "amount": None if rule.amount is None else _m(rule.amount),
        "basis": rule.basis,
    }


def _rule_state(rule: ShareRule, today: date) -> str:
    if rule.starts_on > today:
        return "upcoming"
    return "ended" if rule.ends_on is not None and rule.ends_on < today else "active"


def rules() -> list[dict[str, Any]]:
    """Every rule: those in force first, then those to come, then the ended ones."""
    today = timezone.localdate()
    order = {"active": 0, "upcoming": 1, "ended": 2}
    rows = [
        {
            "id": rule.pk,
            "state": _rule_state(rule, today),
            "doctor": None if rule.doctor is None else _doctor(rule.doctor),
            "service_kind": rule.service_kind,
            "service": None if rule.service is None else _service(rule.service),
            **_terms(rule),
            "starts_on": rule.starts_on,
            "ends_on": rule.ends_on,
            "note": rule.note,
            "created_by": _user(rule.created_by),
            "created_at": rule.created_at,
            "ended_by": _user(rule.ended_by),
        }
        for rule in ShareRule.objects.select_related(
            "doctor__user", "doctor__department", "service", "created_by", "ended_by"
        ).order_by("service_kind", "doctor_id", "service__code", "-starts_on")
    ]
    return sorted(rows, key=lambda row: order[row["state"]])


# --- a month ---------------------------------------------------------------------------------


def _summary(statement: DoctorStatement) -> dict[str, Any]:
    return {
        "id": statement.pk,
        "number": statement.number,
        "status": statement.status,
        "period_start": statement.period_start,
        "period_end": statement.period_end,
        "line_count": statement.line_count,
        "waiting_count": statement.waiting_count,
        "lines_total": _m(statement.lines_total),
        "carried_in": _m(statement.carried_in),
        "net": _m(statement.net),
        "amount_due": _m(statement.amount_due),
        "carried_out": _m(min(statement.net, ZERO)),
        "prepared_at": statement.prepared_at,
        "approved_at": statement.approved_at,
    }


def month(day: date) -> dict[str, Any]:
    """Where the statements of a month stand: one row for each doctor who has a statement of the
    month, an open draft of another month, or a balance."""
    start = ds.month_start(day)
    end = ds.month_end(day)
    today = timezone.localdate()
    statements = {s.doctor_id: s for s in DoctorStatement.objects.filter(period_start=start)}
    drafts = dict(
        DoctorStatement.objects.filter(status=StatementStatus.DRAFT)
        .exclude(period_start=start)
        .values_list("doctor_id", "period_start")
    )
    owed = ledger.balances_by("DOCTOR_PAYABLE", "doctor")
    involved = statements.keys() | drafts.keys() | {pk for pk, amount in owed.items() if amount}
    share_rules = list(ShareRule.objects.all())
    until = engine.day_starts(ds.next_day(min(end, today)))
    return {
        "month": start,
        "month_over": today > end,
        "has_rules": bool(share_rules),
        "unassigned_count": engine.unassigned(share_rules, before=until).count(),
        "rows": [
            {
                "doctor": _doctor(doctor),
                "statement": _summary(statements[doctor.pk]) if doctor.pk in statements else None,
                "draft_month": drafts.get(doctor.pk),
                "balance": _m(owed.get(doctor.pk)),
            }
            for doctor in _doctors().filter(pk__in=involved)
        ],
        "shares_total": _m(sum((s.lines_total for s in statements.values()), ZERO)),
        "due_total": _m(sum((s.amount_due for s in statements.values()), ZERO)),
    }


# --- one statement ---------------------------------------------------------------------------


def _by_service(statement: DoctorStatement) -> list[dict[str, Any]]:
    """What each service earned on this statement (changes of earlier statements apart)."""
    rows = (
        statement.lines.filter(sequence=1)
        .values(
            "service_line__service_id",
            "service_line__service__code",
            "service_line__service__name_ar",
            "service_line__service__name_en",
            "service_line__kind",
        )
        .annotate(
            lines=Count("pk"),
            total_units=Sum("units"),
            base=Sum("base_amount"),
            total=Sum("share"),
        )
        .order_by("service_line__kind", "service_line__service__code")
    )
    return [
        {
            "service": {
                "id": row["service_line__service_id"],
                "code": row["service_line__service__code"],
                "name_ar": row["service_line__service__name_ar"],
                "name_en": row["service_line__service__name_en"],
                "kind": row["service_line__kind"],
            },
            "lines": row["lines"],
            "units": row["total_units"],
            "base_amount": _m(row["base"]),
            "share": _m(row["total"]),
            "center_amount": _m(row["base"] - row["total"]),
        }
        for row in rows
    ]


def _detail(statement: DoctorStatement, viewer: User) -> dict[str, Any]:
    changes = statement.lines.filter(sequence__gt=1).aggregate(
        lines=Count("pk"),
        added=Sum("share", filter=Q(share__gt=0)),
        taken=Sum("share", filter=Q(share__lt=0)),
    )
    center = CenterProfile.load()
    previous = statement.previous
    return {
        **_summary(statement),
        "doctor": _doctor(statement.doctor),
        "is_own": statement.doctor.user_id == viewer.pk,
        "month_over": timezone.localdate() > statement.period_end,
        "previous": None
        if previous is None
        else {"id": previous.pk, "number": previous.number, "period_start": previous.period_start},
        "by_service": _by_service(statement),
        "changes": {
            "lines": changes["lines"],
            "added": _m(changes["added"]),
            "taken_back": _m(changes["taken"]),
        },
        "prepared_by": _user(statement.prepared_by),
        "approved_by": _user(statement.approved_by),
        "center": {
            "name_ar": center.name_ar,
            "name_en": center.name_en,
            "address": center.address,
            "phone": center.phone,
            "registration_no": center.registration_no,
        },
    }


def _statements() -> QuerySet[DoctorStatement]:
    return DoctorStatement.objects.select_related(
        "doctor__user", "doctor__department", "previous", "prepared_by", "approved_by"
    )


def statement(statement_id: int, viewer: User) -> dict[str, Any]:
    return _detail(_statements().get(pk=statement_id), viewer)


def line_rows(lines: Iterable[StatementLine]) -> list[dict[str, Any]]:
    return [
        {
            "id": line.pk,
            "line_no": line.line_no,
            "performed_on": timezone.localdate(line.service_line.performed_at),
            "patient": {
                "id": line.service_line.visit.patient_id,
                "file_no": line.service_line.visit.patient.file_no,
                "full_name_ar": line.service_line.visit.patient.full_name_ar,
                "full_name_en": line.service_line.visit.patient.full_name_en,
            },
            "invoice_number": line.invoice_line.invoice.number,
            "service": _service(line.service_line.service),
            **_terms(line.rule),
            "units": line.units,
            "net_amount": _m(line.net_amount),
            "base_amount": _m(line.base_amount),
            "share_total": _m(line.share_total),
            "share_before": _m(line.share_before),
            "share": _m(line.share),
            "original_statement": None if line.original is None else line.original.statement.number,
        }
        for line in lines
    ]


def full_lines(statement: DoctorStatement) -> QuerySet[StatementLine]:
    return statement.lines.select_related(
        "rule",
        "invoice_line__invoice",
        "original__statement",
        "service_line__service",
        "service_line__visit__patient",
    ).order_by("line_no")


def _lines_page(statement: DoctorStatement, page: int, page_size: int) -> dict[str, Any]:
    out = paginate(full_lines(statement), page, page_size)
    return {**out, "items": line_rows(out["items"])}


def statement_lines(statement_id: int, *, page: int, page_size: int) -> dict[str, Any]:
    return _lines_page(DoctorStatement.objects.get(pk=statement_id), page, page_size)


# --- a doctor's own statements ---------------------------------------------------------------


def _own(viewer: User) -> QuerySet[DoctorStatement]:
    """Approved statements of the viewer. Another doctor's, or a draft, is simply not found."""
    return _statements().filter(doctor__user=viewer, status=StatementStatus.APPROVED)


def own_statements(viewer: User, *, page: int, page_size: int) -> dict[str, Any]:
    out = paginate(_own(viewer).order_by("-period_start"), page, page_size)
    return {**out, "items": [_summary(s) for s in out["items"]]}


def own_statement(viewer: User, statement_id: int) -> dict[str, Any]:
    return _detail(_own(viewer).get(pk=statement_id), viewer)


def own_statement_lines(
    viewer: User, statement_id: int, *, page: int, page_size: int
) -> dict[str, Any]:
    return _lines_page(_own(viewer).get(pk=statement_id), page, page_size)


# --- unassigned work -------------------------------------------------------------------------


def _unassigned_row(line: ServiceLine) -> dict[str, Any]:
    patient = line.visit.patient
    return {
        "id": line.pk,
        "service": _service(line.service),
        "quantity": int(line.quantity),
        "performed_at": line.performed_at,
        "performed_by": _user(line.performed_by),
        "ordered_by": _user(line.ordered_by),
        "visit_number": line.visit.number,
        "patient": {
            "id": patient.pk,
            "file_no": patient.file_no,
            "full_name_ar": patient.full_name_ar,
            "full_name_en": patient.full_name_en,
        },
    }


def unassigned_page(
    through: date, *, kind: str | None, page: int, page_size: int
) -> dict[str, Any]:
    """Performed work no record names a doctor for, through the month of ``through``."""
    end = min(ds.month_end(through), timezone.localdate())
    lines = engine.unassigned(ShareRule.objects.all(), before=engine.day_starts(ds.next_day(end)))
    if kind is not None:
        lines = lines.filter(kind=kind)
    out = paginate(
        lines.select_related("service", "performed_by", "ordered_by", "visit__patient").order_by(
            "performed_at", "pk"
        ),
        page,
        page_size,
    )
    return {**out, "items": [_unassigned_row(line) for line in out["items"]]}
