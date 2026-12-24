"""Doctor statements: what their work gave the doctors in the period (FEATURES 12.12, ADR 0035).

Read from the stored statements of the months the period touches. Only approved ones are money
the center owes; drafts are listed, never added up.
"""

from __future__ import annotations

from django.db.models import Count, Q, Sum

from apps.core.models import DoctorProfile
from apps.doctor_shares.models import DoctorStatement, StatementLine, StatementStatus
from apps.ledger import services as ledger
from apps.reports import labels
from apps.reports.kit import (
    Cell,
    Column,
    Filters,
    Metric,
    Option,
    Report,
    Section,
    as_money,
    capped,
    label,
    m,
    person,
    sum_column,
    totals,
)

_BY_DOCTOR = [
    Column("doctor", "name"),
    Column("statements", "int"),
    Column("share", "money"),
    Column("amount_due", "money"),
    Column("owed_now", "money"),
]
_BY_SERVICE = [Column("service", "name"), Column("count", "int"), Column("share", "money")]
_STATEMENTS = [
    Column("month", "date"),
    Column("doctor", "name"),
    Column("statement_no", "code"),
    Column("status", "name"),
    Column("lines", "int"),
    Column("share", "money"),
    Column("carried_in", "money"),
    Column("statement_net", "money"),
    Column("amount_due", "money"),
]


def doctor_statements(filters: Filters) -> Report:
    """Doctors' shares by doctor and by service, and the statements they came from."""
    doctors = DoctorProfile.objects.select_related("user").in_bulk()
    statements = DoctorStatement.objects.filter(
        period_start__lte=filters.date_to, period_end__gte=filters.date_from
    )
    if filters.user_id is not None:
        statements = statements.filter(doctor__user_id=filters.user_id)
    approved = statements.filter(status=StatementStatus.APPROVED).order_by()
    owed = ledger.balances_by("DOCTOR_PAYABLE", "doctor")

    by_doctor: list[dict[str, Cell]] = [
        {
            "doctor": person(doctors[row["doctor_id"]].user),
            "statements": row["n"],
            "share": m(row["share"]),
            "amount_due": m(row["due"]),
            "owed_now": m(owed.get(row["doctor_id"])),
        }
        for row in approved.values("doctor_id").annotate(
            n=Count("pk"), share=Sum("lines_total"), due=Sum("net", filter=Q(net__gt=0))
        )
    ]
    by_doctor.sort(key=lambda row: as_money(row["share"]), reverse=True)
    by_service: list[dict[str, Cell]] = [
        {
            "service": label(
                row["service_line__service__name_ar"], row["service_line__service__name_en"]
            ),
            "count": row["n"],
            "share": m(row["total"]),
        }
        for row in StatementLine.objects.filter(statement__in=approved)
        .values(
            "service_line__service_id",
            "service_line__service__name_ar",
            "service_line__service__name_en",
        )
        .annotate(n=Count("pk"), total=Sum("share"))
        .order_by("-total")
    ]
    rows: list[dict[str, Cell]] = [
        {
            "month": s.period_start,
            "doctor": person(doctors[s.doctor_id].user),
            "statement_no": s.number,
            "status": labels.name(f"doctor_statement.{s.status}"),
            "lines": s.line_count,
            "share": s.lines_total,
            "carried_in": s.carried_in,
            "statement_net": s.net,
            "amount_due": s.amount_due,
        }
        for s in statements.order_by("-period_start", "doctor__user__username")
    ]
    listed, truncated = capped(rows)

    drafts = sum(1 for row in rows if row["statement_no"] is None)
    owed_now = sum_column(by_doctor, "owed_now")
    report = Report(
        "doctor_statements",
        filters,
        users=[
            Option(d.user_id, person(d.user))
            for d in sorted(doctors.values(), key=lambda d: d.user.username)
        ],
    )
    report.metrics = [
        Metric("doctor_shares", sum_column(by_doctor, "share"), tone="primary"),
        Metric("doctor_shares_due", sum_column(by_doctor, "amount_due")),
        Metric("doctor_shares_owed", owed_now, tone="warning" if owed_now > 0 else "neutral"),
        Metric("doctor_drafts", drafts, "int", tone="warning" if drafts else "neutral"),
    ]
    report.sections = [
        Section("by_doctor", _BY_DOCTOR, by_doctor, totals(by_doctor, _BY_DOCTOR, "doctor")),
        Section("by_service", _BY_SERVICE, by_service, totals(by_service, _BY_SERVICE, "service")),
        # No totals: drafts are listed beside approved statements.
        Section("doctor_statements", _STATEMENTS, listed, None, truncated),
    ]
    report.notes = ["doctor_statements_scope", "doctor_statements_owed"]
    return report
