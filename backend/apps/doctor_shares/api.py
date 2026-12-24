"""``/api/doctor_shares``: share rules, who performed, and monthly doctor statements
(FEATURES 5.14, 12.12, ADR 0035).

Routers stay thin (ARCHITECTURE 4.2): one ``require_perm``, schema in/out and one call into
``apps.doctor_shares.services`` (commands) or ``queries`` (reads). ``/mine`` is the only part a
doctor may be given: it answers with the reader's own approved statements, and 404 for any
other.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from django.http import HttpRequest, HttpResponse
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import AuthenticationError

from api.pagination import PageParams
from api.permissions import require_perm
from api.ping import add_ping
from api.schemas import ERROR_RESPONSES, ErrorOut, Page
from apps.catalog.models import Service
from apps.core.models import DoctorProfile, User
from apps.doctor_shares import export, queries, services
from apps.doctor_shares.schemas import (
    DoctorShareApproveIn,
    DoctorShareKind,
    DoctorShareLineOut,
    DoctorShareMonthOut,
    DoctorShareOptionsOut,
    DoctorSharePerformerIn,
    DoctorSharePerformerOut,
    DoctorSharePrepareIn,
    DoctorShareRuleEndIn,
    DoctorShareRuleIn,
    DoctorShareRuleOut,
    DoctorShareStatementDetailOut,
    DoctorShareStatementOut,
    DoctorShareUnassignedOut,
)
from domain.money import money

doctor_shares_router = Router(tags=["doctor_shares"])
add_ping(doctor_shares_router, "doctor_shares")

_READ = {**ERROR_RESPONSES, 404: ErrorOut}
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _user(request: HttpRequest) -> User:
    user = request.user
    if not isinstance(user, User):  # pragma: no cover - the router's auth guarantees a User
        raise AuthenticationError()
    return user


def _doctor(doctor_id: int | None) -> DoctorProfile | None:
    return None if doctor_id is None else DoctorProfile.objects.get(pk=doctor_id)


class DoctorShareMonthParams(Schema):
    month: date = Field(..., description="Any day of the month.")


class DoctorShareUnassignedParams(PageParams):
    month: date = Field(..., description="Work of this month and earlier ones.")
    kind: DoctorShareKind | None = None


class DoctorShareExportParams(Schema):
    language: Literal["ar", "en"] = "ar"


# --- rules -----------------------------------------------------------------------------------


@doctor_shares_router.get(
    "/options",
    response={200: DoctorShareOptionsOut, **_READ},
    operation_id="doctor_shares_get_options",
    summary="Doctors, and the services doctors may have a share in",
)
@require_perm("doctor_shares.view")
def get_options(request: HttpRequest) -> Any:
    return queries.options()


@doctor_shares_router.get(
    "/rules",
    response={200: list[DoctorShareRuleOut], **_READ},
    operation_id="doctor_shares_list_rules",
    summary="Every share rule: in force, to come and ended",
)
@require_perm("doctor_shares.view")
def list_rules(request: HttpRequest) -> Any:
    return queries.rules()


@doctor_shares_router.post(
    "/rules",
    response={201: list[DoctorShareRuleOut], **_READ},
    operation_id="doctor_shares_create_rule",
    summary="Add a dated rule, alone or in place of the one in force; answers every rule",
    description=(
        "409 SHARE_RULE_INVALID, SHARE_RULE_OVERLAP, SHARE_RULE_CHANGES_EARNED, "
        "SHARE_RULE_PERIOD_CLOSED, SHARE_RULE_END_PAST."
    ),
)
@require_perm("doctor_shares.manage_rules")
def create_rule(request: HttpRequest, payload: DoctorShareRuleIn) -> Any:
    services.create_rule(
        actor=_user(request),
        doctor=_doctor(payload.doctor_id),
        service=None if payload.service_id is None else Service.objects.get(pk=payload.service_id),
        service_kind=payload.service_kind or "",
        method=payload.method,
        percent=None if payload.percent is None else money(payload.percent),
        amount=None if payload.amount is None else money(payload.amount),
        basis=payload.basis,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        note=payload.note,
        replace=payload.replace,
    )
    return Status(201, queries.rules())


@doctor_shares_router.post(
    "/rules/{rule_id}/end",
    response={200: list[DoctorShareRuleOut], **_READ},
    operation_id="doctor_shares_end_rule",
    summary="Give a rule its last day, today or later; answers every rule",
    description="409 SHARE_RULE_ENDED, SHARE_RULE_END_PAST, SHARE_RULE_INVALID, "
    "SHARE_RULE_OVERLAP.",
)
@require_perm("doctor_shares.manage_rules")
def end_rule(request: HttpRequest, rule_id: int, payload: DoctorShareRuleEndIn) -> Any:
    services.end_rule(rule_id, last_day=payload.last_day, actor=_user(request))
    return queries.rules()


@doctor_shares_router.delete(
    "/rules/{rule_id}",
    response={200: list[DoctorShareRuleOut], **_READ},
    operation_id="doctor_shares_cancel_rule",
    summary="Remove a rule that has not started; answers every rule",
    description="409 SHARE_RULE_STARTED.",
)
@require_perm("doctor_shares.manage_rules")
def cancel_rule(request: HttpRequest, rule_id: int) -> Any:
    services.cancel_rule(rule_id, actor=_user(request))
    return queries.rules()


# --- who performed ---------------------------------------------------------------------------


@doctor_shares_router.get(
    "/unassigned",
    response={200: Page[DoctorShareUnassignedOut], **_READ},
    operation_id="doctor_shares_list_unassigned",
    summary="Performed work no record names a doctor for, oldest first",
)
@require_perm("doctor_shares.view")
def list_unassigned(request: HttpRequest, params: Query[DoctorShareUnassignedParams]) -> Any:
    return queries.unassigned_page(
        params.month, kind=params.kind, page=params.page, page_size=params.page_size
    )


@doctor_shares_router.post(
    "/performers",
    response={200: DoctorSharePerformerOut, **_READ},
    operation_id="doctor_shares_record_performer",
    summary="Say which doctor performed these services, or that none did",
    description=(
        "409 SHARE_LINE_NOT_PERFORMED, SHARE_LINE_HAS_DOCTOR, SHARE_LINE_STATED, "
        "SHARE_SELF_ASSIGNMENT."
    ),
)
@require_perm("doctor_shares.prepare")
def record_performer(request: HttpRequest, payload: DoctorSharePerformerIn) -> Any:
    recorded = services.record_performer(
        payload.line_ids,
        doctor=_doctor(payload.doctor_id),
        note=payload.note,
        actor=_user(request),
    )
    return {"recorded": recorded}


# --- statements ------------------------------------------------------------------------------


@doctor_shares_router.get(
    "/month",
    response={200: DoctorShareMonthOut, **_READ},
    operation_id="doctor_shares_get_month",
    summary="Where the doctors' statements of a month stand, and what is owed to each doctor",
)
@require_perm("doctor_shares.view")
def get_month(request: HttpRequest, params: Query[DoctorShareMonthParams]) -> Any:
    return queries.month(params.month)


@doctor_shares_router.post(
    "/statements",
    response={200: DoctorShareMonthOut, **_READ},
    operation_id="doctor_shares_prepare_statements",
    summary="Draft the month's statements, or bring the drafts up to date",
    description=(
        "One doctor or every doctor who earned something. For one doctor: 409 "
        "DOCTOR_STATEMENT_EMPTY, DOCTOR_STATEMENT_FROZEN, DOCTOR_STATEMENT_PASSED, "
        "DOCTOR_STATEMENT_DRAFT_OPEN, DOCTOR_STATEMENT_NOT_STARTED."
    ),
)
@require_perm("doctor_shares.prepare")
def prepare_statements(request: HttpRequest, payload: DoctorSharePrepareIn) -> Any:
    doctor = _doctor(payload.doctor_id)
    if doctor is None:
        services.prepare_all(payload.month, actor=_user(request))
    else:
        services.prepare_statement(doctor, payload.month, actor=_user(request))
    return queries.month(payload.month)


@doctor_shares_router.get(
    "/statements/{statement_id}",
    response={200: DoctorShareStatementDetailOut, **_READ},
    operation_id="doctor_shares_get_statement",
    summary="One statement with its totals and what each service earned",
)
@require_perm("doctor_shares.view")
def get_statement(request: HttpRequest, statement_id: int) -> Any:
    return queries.statement(statement_id, _user(request))


@doctor_shares_router.get(
    "/statements/{statement_id}/lines",
    response={200: Page[DoctorShareLineOut], **_READ},
    operation_id="doctor_shares_list_statement_lines",
    summary="The lines of a statement",
)
@require_perm("doctor_shares.view")
def list_statement_lines(request: HttpRequest, statement_id: int, params: Query[PageParams]) -> Any:
    return queries.statement_lines(statement_id, page=params.page, page_size=params.page_size)


@doctor_shares_router.get(
    "/statements/{statement_id}/export",
    response={200: None, **_READ},
    operation_id="doctor_shares_export_statement",
    summary="The whole statement as an Excel workbook (.xlsx attachment)",
)
@require_perm("doctor_shares.view")
def export_statement(
    request: HttpRequest, statement_id: int, params: Query[DoctorShareExportParams]
) -> HttpResponse:
    name, content = export.statement_workbook(statement_id, params.language)
    response = HttpResponse(content, content_type=_XLSX)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


@doctor_shares_router.post(
    "/statements/{statement_id}/approve",
    response={200: DoctorShareStatementDetailOut, **_READ},
    operation_id="doctor_shares_approve_statement",
    summary="Freeze and number a draft, and post what the center owes the doctor",
    description=(
        "409 DOCTOR_STATEMENT_CHANGED (the draft was brought up to date: look again), "
        "DOCTOR_STATEMENT_PERIOD_OPEN, DOCTOR_STATEMENT_SELF_APPROVAL, "
        "DOCTOR_STATEMENT_FROZEN, DOCTOR_STATEMENT_EMPTY."
    ),
)
@require_perm("doctor_shares.approve")
def approve_statement(
    request: HttpRequest, statement_id: int, payload: DoctorShareApproveIn
) -> Any:
    services.approve_statement(statement_id, actor=_user(request), seen_net=money(payload.seen_net))
    return queries.statement(statement_id, _user(request))


@doctor_shares_router.delete(
    "/statements/{statement_id}",
    response={204: None, **_READ},
    operation_id="doctor_shares_discard_statement",
    summary="Discard a draft; what it listed stays to be stated",
    description="409 DOCTOR_STATEMENT_FROZEN.",
)
@require_perm("doctor_shares.prepare")
def discard_statement(request: HttpRequest, statement_id: int) -> Any:
    services.discard_statement(statement_id, actor=_user(request))
    return Status(204, None)


# --- a doctor's own --------------------------------------------------------------------------


@doctor_shares_router.get(
    "/mine",
    response={200: Page[DoctorShareStatementOut], **_READ},
    operation_id="doctor_shares_list_mine",
    summary="The reader's own approved statements, newest first",
)
@require_perm("doctor_shares.view_own")
def list_mine(request: HttpRequest, params: Query[PageParams]) -> Any:
    return queries.own_statements(_user(request), page=params.page, page_size=params.page_size)


@doctor_shares_router.get(
    "/mine/{statement_id}",
    response={200: DoctorShareStatementDetailOut, **_READ},
    operation_id="doctor_shares_get_mine",
    summary="One of the reader's own approved statements",
)
@require_perm("doctor_shares.view_own")
def get_mine(request: HttpRequest, statement_id: int) -> Any:
    return queries.own_statement(_user(request), statement_id)


@doctor_shares_router.get(
    "/mine/{statement_id}/lines",
    response={200: Page[DoctorShareLineOut], **_READ},
    operation_id="doctor_shares_list_my_lines",
    summary="The lines of one of the reader's own approved statements",
)
@require_perm("doctor_shares.view_own")
def list_my_lines(request: HttpRequest, statement_id: int, params: Query[PageParams]) -> Any:
    return queries.own_statement_lines(
        _user(request), statement_id, page=params.page, page_size=params.page_size
    )
