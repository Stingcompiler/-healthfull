"""A doctor's statement as an Excel workbook: its totals, then every line.

It is built as a report (``apps.reports.kit``), so amounts, dates, languages and protection
against spreadsheet formulas are those of every other export.
"""

from __future__ import annotations

from django.utils.timezone import localdate

from apps.doctor_shares import queries
from apps.doctor_shares.models import DoctorStatement
from apps.reports import labels
from apps.reports.export import workbook
from apps.reports.kit import Cell, Column, Filters, Metric, Report, Section, person, totals
from domain.money import ZERO

__all__ = ["statement_workbook"]

_COLUMNS = [
    Column("performed_on", "date"),
    Column("patient", "name"),
    Column("file_no", "code"),
    Column("invoice_no", "code"),
    Column("service", "name"),
    Column("quantity", "int"),
    Column("net", "money"),
    Column("share_base", "money"),
    Column("share_total", "money"),
    Column("share_before", "money"),
    Column("share", "money"),
    Column("changes_statement", "code"),
]


def statement_workbook(statement_id: int, language: str = "ar") -> tuple[str, bytes]:
    """The ``.xlsx`` of a statement, draft or approved, and its download name."""
    statement = DoctorStatement.objects.select_related("doctor__user").get(pk=statement_id)
    report = Report("doctor_statement", Filters(statement.period_start, statement.period_end))
    report.metrics = [
        Metric("statement_doctor", person(statement.doctor.user), "name"),
        Metric("statement_no", statement.number or "", "text"),
        Metric("statement_status", labels.name(f"doctor_statement.{statement.status}"), "name"),
        Metric("lines_total", statement.lines_total),
        Metric("carried_in", statement.carried_in),
        Metric("statement_net", statement.net),
        Metric("amount_due", statement.amount_due),
        Metric("carried_out", min(statement.net, ZERO)),
    ]
    rows: list[dict[str, Cell]] = []
    for line in queries.full_lines(statement).iterator(chunk_size=2000):
        done, patient = line.service_line, line.service_line.visit.patient
        rows.append(
            {
                "performed_on": localdate(done.performed_at),
                "patient": {"ar": patient.full_name_ar, "en": patient.full_name_en},
                "file_no": patient.file_no,
                "invoice_no": line.invoice_line.invoice.number,
                "service": {"ar": done.service.name_ar, "en": done.service.name_en},
                "quantity": line.units,
                "net": line.net_amount,
                "share_base": line.base_amount,
                "share_total": line.share_total,
                "share_before": line.share_before,
                "share": line.share,
                "changes_statement": None
                if line.original is None
                else line.original.statement.number,
            }
        )
    foot = totals(rows, [_COLUMNS[0], Column("share", "money")], "performed_on")
    report.sections = [Section("lines", _COLUMNS, rows, foot)]
    _, content = workbook(report, ("dates",), language)
    number = statement.number or f"doctor-statement-draft-{statement.pk}"
    return f"{number}-{'ar' if language == 'ar' else 'en'}.xlsx", content
