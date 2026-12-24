"""The report catalog: key, area, permission, filters and default period of each report.

``apps.reports.api`` builds one read endpoint and one Excel endpoint per entry, each behind
the entry's single permission. The frontend catalog (``src/features/reports/catalog.ts``)
lists the same keys and codes; a frontend test reads this file and fails on any drift.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from apps.reports import doctor_statements, gross_margin, operating, queries
from apps.reports.kit import DefaultRange, FilterName, Filters, Report

Area = Literal["finance", "exceptions", "payers", "stock", "visits", "lab"]


@dataclass(frozen=True, slots=True)
class ReportSpec:
    key: str
    area: Area
    permission: str
    filters: tuple[FilterName, ...]
    default: DefaultRange
    run: Callable[[Filters], Report]
    #: Further codes the reader must hold: a report that sets cost against sales needs both the
    #: finance and the stock one (ADR 0032).
    also: tuple[str, ...] = ()


REPORTS: dict[str, ReportSpec] = {
    spec.key: spec
    for spec in (
        ReportSpec(
            "revenue",
            "finance",
            "reports.view_finance",
            ("dates", "department"),
            "today",
            queries.revenue,
        ),
        ReportSpec(
            "gross_margin",
            "finance",
            "reports.view_finance",
            ("dates",),
            "month",
            gross_margin.gross_margin,
            also=("reports.view_stock",),
        ),
        ReportSpec(
            "shift_variances",
            "finance",
            "reports.view_finance",
            ("dates", "user"),
            "month",
            queries.shift_variances,
        ),
        ReportSpec(
            "pending_transfers",
            "finance",
            "reports.view_finance",
            ("user",),
            "none",
            queries.pending_transfers,
        ),
        ReportSpec(
            "adjustments",
            "finance",
            "reports.view_finance",
            ("dates", "department", "user"),
            "month",
            queries.adjustments,
        ),
        ReportSpec(
            "doctor_statements",
            "finance",
            "reports.view_finance",
            ("dates", "user"),
            "month",
            doctor_statements.doctor_statements,
            # What each doctor earns is not every finance reader's business (ADR 0035).
            also=("doctor_shares.view",),
        ),
        ReportSpec(
            "operating_result",
            "finance",
            "reports.view_finance",
            ("dates",),
            "month",
            operating.operating_result,
            also=("reports.view_stock", "payables.view", "doctor_shares.view"),
        ),
        ReportSpec(
            "expenses",
            "finance",
            "reports.view_finance",
            ("dates",),
            "month",
            operating.expenses,
            also=("payables.view",),
        ),
        ReportSpec(
            "supplier_debts",
            "finance",
            "reports.view_finance",
            (),
            "none",
            operating.supplier_debts,
            also=("payables.view",),
        ),
        ReportSpec(
            "payer_receivables",
            "payers",
            "reports.view_finance",
            ("as_of",),
            "none",
            queries.payer_receivables,
        ),
        ReportSpec(
            "requested_not_invoiced",
            "exceptions",
            "reports.view_exceptions",
            ("department",),
            "none",
            queries.requested_not_invoiced,
        ),
        ReportSpec(
            "paid_not_performed",
            "exceptions",
            "reports.view_exceptions",
            ("department",),
            "none",
            queries.paid_not_performed,
        ),
        ReportSpec(
            "performed_by_authorization",
            "exceptions",
            "reports.view_exceptions",
            ("dates", "department"),
            "month",
            queries.performed_by_authorization,
        ),
        ReportSpec(
            "stock_valuation",
            "stock",
            "reports.view_stock",
            (),
            "none",
            queries.stock_valuation,
        ),
        ReportSpec(
            "stock_movement",
            "stock",
            "reports.view_stock",
            ("dates",),
            "month",
            queries.stock_movement,
        ),
        ReportSpec(
            "stock_variance",
            "stock",
            "reports.view_stock",
            ("dates",),
            "month",
            queries.stock_variance,
        ),
        ReportSpec(
            "stock_expiry",
            "stock",
            "reports.view_stock",
            ("days",),
            "none",
            queries.stock_expiry,
        ),
        ReportSpec(
            "visits",
            "visits",
            "reports.view_visits",
            ("dates", "department", "user"),
            "week",
            queries.visits,
        ),
        ReportSpec(
            "lab_turnaround",
            "lab",
            "reports.view_lab",
            ("dates",),
            "week",
            queries.lab_turnaround,
        ),
    )
}
