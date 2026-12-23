"""Read models of the patient portal (FEATURES 15.2). Each function takes the signed-in
:class:`~apps.portal.services.PortalPrincipal` and reads only that person's files, so an id
of anyone else's row raises ``DoesNotExist`` (404, never 403: the portal does not confirm
that someone else's record exists).

Data minimization: patients see the patient share and what they paid, never payer shares,
coverage rules or claim states; approved lab results only (the current approved version,
flagged when it amends an earlier one), never drafts; no staff-internal notes.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Prefetch, Q, QuerySet
from django.utils import timezone

from apps.billing import services as billing
from apps.billing.models import DocumentStatus, Invoice
from apps.catalog import services as catalog
from apps.core import services as core
from apps.core.models import (
    CenterMedia,
    CenterMediaKind,
    CenterProfile,
    Department,
    DoctorProfile,
    User,
)
from apps.lab.models import LabTest, ResultStatus, ResultValue, ResultVersion
from apps.orders import services as orders
from apps.orders.models import FulfilmentStatus, ServiceLine
from apps.patients.models import Patient
from apps.payments import services as payments
from apps.payments.models import Allocation, Payment
from apps.payments.models import Verification as PaymentVerification
from apps.portal import conf
from apps.portal.services import PortalPrincipal, bookable_doctor
from apps.visits import services as visits
from apps.visits.models import Appointment, AppointmentStatus, DoctorSchedule, Visit
from domain import appointments as dappt
from domain import center_page as dcenter
from domain import portal as dportal
from domain import public_site as public_rules
from domain.money import ZERO, money
from domain.payments import Verification
from domain.portal import BookingRules
from domain.portal_status import (
    booking_display,
    invoice_display,
    order_display,
    visit_display,
)

__all__ = [
    "appointment",
    "appointments",
    "balance",
    "booking_days",
    "booking_doctors",
    "booking_slots",
    "invoice_detail",
    "invoices",
    "me",
    "prescriptions",
    "receipt_detail",
    "receipts",
    "result_detail",
    "results",
    "summary",
    "visit_list",
    "visit_timeline",
]

_ABNORMAL = frozenset({"low", "high", "critical_low", "critical_high", "abnormal"})
_RECENT_LIMIT = 50


def _m(value: Decimal) -> str:
    return format(money(value), "f")


def _names(user: User | None) -> dict[str, str] | None:
    if user is None:
        return None
    return {"name_ar": user.display_name_ar, "name_en": user.display_name_en}


def _doctor_json(doctor: DoctorProfile) -> dict[str, Any]:
    return {
        "id": doctor.pk,
        "name_ar": doctor.user.display_name_ar,
        "name_en": doctor.user.display_name_en,
        "specialty_ar": doctor.specialty_ar,
        "specialty_en": doctor.specialty_en,
        "department_ar": doctor.department.name_ar,
        "department_en": doctor.department.name_en,
    }


# --- profile and home ----------------------------------------------------------------------


def me(principal: PortalPrincipal) -> dict[str, Any]:
    p = principal.person()
    return {
        "file_no": p.file_no,
        "full_name_ar": p.full_name_ar,
        "full_name_en": p.full_name_en,
        "sex": p.sex,
        "date_of_birth": p.date_of_birth,
        "phone_masked": dportal.mask_phone(p.phone_norm or p.phone),
        "idle_seconds": int(conf.session_idle().total_seconds()),
    }


def summary(principal: PortalPrincipal) -> dict[str, Any]:
    """The home cards: the next appointment, the latest results and the balance."""
    upcoming = appointments(principal)["upcoming"]
    return {
        "next_appointment": upcoming[0] if upcoming else None,
        "latest_results": results(principal)[:3],
        "balance": balance(principal),
    }


# --- appointments --------------------------------------------------------------------------


def _appointment_rows(files: Iterable[int]) -> QuerySet[Appointment]:
    return Appointment.objects.filter(patient_id__in=list(files)).select_related(
        "doctor__user", "doctor__department", "department", "cancel_reason"
    )


def _appointment_json(a: Appointment, *, now: datetime, rules: BookingRules) -> dict[str, Any]:
    holds = dappt.holds_slot(a.status, a.expires_at, now=now)
    booked = a.status == AppointmentStatus.BOOKED
    can_move = dportal.can_reschedule(a.starts_at, booked=booked, now=now, rules=rules)
    return {
        "id": a.pk,
        "starts_at": a.starts_at,
        "ends_at": a.ends_at,
        "status": a.status,
        "display_status": booking_display(
            a.status,
            cancel_reason=a.cancel_reason.code if a.cancel_reason else None,
            was_request=a.expires_at is not None and a.approved_at is None,
            expired=a.status == AppointmentStatus.REQUESTED and not holds,
        ),
        "expires_at": a.expires_at if a.status == AppointmentStatus.REQUESTED else None,
        "doctor": _doctor_json(a.doctor),
        "can_cancel": dportal.can_cancel(a.starts_at, booked=holds, now=now, rules=rules),
        "cancel_until": a.starts_at - rules.cancel_cutoff if holds else None,
        "can_reschedule": can_move,
        "reschedule_until": (
            a.starts_at - rules.reschedule_cutoff if booked and rules.reschedule_allowed else None
        ),
    }


def appointment(principal: PortalPrincipal, appointment_id: int) -> dict[str, Any]:
    """Raises: Appointment.DoesNotExist (not the person's appointment: 404)."""
    row = _appointment_rows(principal.file_ids()).get(pk=appointment_id)
    return _appointment_json(row, now=timezone.now(), rules=core.booking_rules())


def appointments(principal: PortalPrincipal) -> dict[str, Any]:
    """Upcoming bookings (soonest first) and the last 20 past or closed ones."""
    now = timezone.now()
    rows = _appointment_rows(principal.file_ids())
    upcoming = rows.filter(
        Q(status=AppointmentStatus.BOOKED)
        | Q(status=AppointmentStatus.REQUESTED, expires_at__gt=now),
        ends_at__gt=now,
    ).order_by("starts_at", "id")
    past = rows.exclude(pk__in=upcoming.values("pk")).order_by("-starts_at", "-id")[:20]
    rules = core.booking_rules()
    return {
        "upcoming": [_appointment_json(a, now=now, rules=rules) for a in upcoming],
        "past": [_appointment_json(a, now=now, rules=rules) for a in past],
        "rules": {
            "max_open": rules.max_open,
            "cancel_cutoff_hours": int(rules.cancel_cutoff.total_seconds() // 3600),
            "horizon_days": rules.horizon_days,
            "reschedule_allowed": rules.reschedule_allowed,
            "reschedule_cutoff_hours": int(rules.reschedule_cutoff.total_seconds() // 3600),
            "require_approval": core.request_rules().require_approval,
        },
    }


def booking_doctors() -> list[dict[str, Any]]:
    """Doctors who take portal bookings: active, offered online (``online_bookable``, ADR
    0029 B), with an active weekly schedule.

    Raises: DomainError ``ONLINE_BOOKING_DISABLED`` (as the days and slots reads)."""
    core.require_online_booking()
    doctors = (
        DoctorProfile.objects.filter(
            active=True, online_bookable=True, user__is_active=True, schedules__active=True
        )
        .select_related("user", "department")
        .distinct()
        .order_by("department__sort_order", "department__code", "user__username")
    )
    return [_doctor_json(d) for d in doctors]


def _offered_rules() -> BookingRules:
    """The booking rules for what is offered (with the review window while approval is on)."""
    return public_rules.offered_booking_rules(core.booking_rules(), core.request_rules())


def _bookable_starts(
    doctor: DoctorProfile, on: date, *, now: datetime, rules: BookingRules
) -> list[datetime]:
    return dportal.bookable(
        [start for start, _ in visits.available_slots(doctor, on, now=now)],
        now=now,
        today=timezone.localdate(),
        rules=rules,
        day_of=lambda d: timezone.localtime(d).date(),
    )


def booking_days(doctor_id: int) -> list[date]:
    """The local days, from today to the booking horizon, with at least one bookable slot."""
    core.require_online_booking()
    doctor = bookable_doctor(doctor_id)
    now = timezone.now()
    today = timezone.localdate()
    weekdays = set(
        DoctorSchedule.objects.filter(doctor=doctor, active=True).values_list("weekday", flat=True)
    )
    rules = _offered_rules()
    days = []
    for offset in range(rules.horizon_days + 1):
        on = today + timedelta(days=offset)
        if on.weekday() in weekdays and _bookable_starts(doctor, on, now=now, rules=rules):
            days.append(on)
    return days


def booking_slots(doctor_id: int, on: date) -> dict[str, Any]:
    core.require_online_booking()
    doctor = bookable_doctor(doctor_id)
    now = timezone.now()
    starts = set(_bookable_starts(doctor, on, now=now, rules=_offered_rules()))
    slots = [
        {"starts_at": s, "ends_at": e}
        for s, e in visits.available_slots(doctor, on, now=now)
        if s in starts
    ]
    return {"doctor": _doctor_json(doctor), "day": on, "slots": slots}


# --- lab results ---------------------------------------------------------------------------


def _approved_versions(files: Iterable[int]) -> QuerySet[ResultVersion]:
    """The current approved version of each lab line of the person (never a draft, never a
    superseded version)."""
    return (
        ResultVersion.objects.filter(
            status=ResultStatus.APPROVED,
            result_set__service_line__visit__patient_id__in=list(files),
        )
        .exclude(result_set__service_line__fulfilment_status=FulfilmentStatus.CANCELLED)
        .select_related(
            "result_set__test__service",
            "result_set__service_line__visit__patient",
            "result_set__service_line__ordered_by",
        )
        .prefetch_related(
            Prefetch("values", queryset=ResultValue.objects.select_related("parameter"))
        )
    )


def _shown_value(v: ResultValue) -> str:
    if v.value_numeric is None:
        return v.value_text
    places = Decimal(1).scaleb(-v.parameter.decimals)
    return format(v.value_numeric.quantize(places), "f")


def _dec(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


def _result_summary(v: ResultVersion) -> dict[str, Any]:
    line = v.result_set.service_line
    test: LabTest = v.result_set.test
    return {
        "line_id": line.pk,
        "test_name_ar": test.service.name_ar,
        "test_name_en": test.service.name_en,
        "ordered_at": line.ordered_at,
        "approved_at": v.approved_at,
        "amended": v.amends_id is not None,
        "abnormal": any(val.flag in _ABNORMAL for val in v.values.all()),
    }


def results(principal: PortalPrincipal) -> list[dict[str, Any]]:
    versions = _approved_versions(principal.file_ids()).order_by("-approved_at", "-id")
    return [_result_summary(v) for v in versions[:_RECENT_LIMIT]]


def _center() -> dict[str, str]:
    c = CenterProfile.load()
    return {"name_ar": c.name_ar, "name_en": c.name_en, "address": c.address, "phone": c.phone}


def _patient_head(p: Patient) -> dict[str, Any]:
    return {
        "file_no": p.file_no,
        "full_name_ar": p.full_name_ar,
        "full_name_en": p.full_name_en,
        "sex": p.sex,
        "date_of_birth": p.date_of_birth,
    }


def result_detail(principal: PortalPrincipal, line_id: int) -> dict[str, Any]:
    """One approved result with its values, for viewing and printing.

    Raises:
        ResultVersion.DoesNotExist: not the person's line, or no approved version yet (404).
    """
    v = _approved_versions(principal.file_ids()).get(result_set__service_line_id=line_id)
    line: ServiceLine = v.result_set.service_line
    values = sorted(v.values.all(), key=lambda x: (x.parameter.sort_order, x.parameter.code, x.pk))
    return {
        **_result_summary(v),
        "center": _center(),
        "patient": _patient_head(line.visit.patient),
        "visit_number": line.visit.number,
        "ordered_by": _names(line.ordered_by),
        "comment": v.comment,
        "values": [
            {
                "parameter_code": val.parameter.code,
                "name_ar": val.parameter.name_ar,
                "name_en": val.parameter.name_en,
                "value": _shown_value(val),
                "unit": val.unit or val.parameter.unit,
                "reference_low": _dec(val.reference_low),
                "reference_high": _dec(val.reference_high),
                "reference_text": val.reference_text,
                "flag": val.flag,
            }
            for val in values
        ],
    }


# --- prescriptions and instructions --------------------------------------------------------


def _dispense_state(line: ServiceLine) -> str:
    if line.fulfilment_status == FulfilmentStatus.PERFORMED:
        return "dispensed"
    if line.fulfilment_status == FulfilmentStatus.IN_PROGRESS:
        return "partly_dispensed"
    return "not_dispensed"


def prescriptions(principal: PortalPrincipal) -> dict[str, Any]:
    """Prescribed drugs with how to take them (newest visit first), and the preparation
    instructions of lab tests still to be done."""
    files = principal.file_ids()
    drug_lines = (
        ServiceLine.objects.filter(
            visit__patient_id__in=files, kind="drug", prescription__isnull=False
        )
        .exclude(fulfilment_status=FulfilmentStatus.CANCELLED)
        .select_related("service", "prescription", "visit", "ordered_by")
        .order_by("-ordered_at", "-id")[:_RECENT_LIMIT]
    )
    visits_out: dict[int, dict[str, Any]] = {}
    for line in drug_lines:
        rx = line.prescription
        entry = visits_out.setdefault(
            line.visit_id,
            {
                "visit_number": line.visit.number,
                "date": timezone.localdate(line.visit.created_at),
                "prescriber": _names(line.ordered_by),
                "items": [],
            },
        )
        entry["items"].append(
            {
                "line_id": line.pk,
                "name_ar": line.service.name_ar,
                "name_en": line.service.name_en,
                "dose": rx.dose,
                "route": rx.route,
                "frequency_code": rx.frequency_code,
                "frequency_per_day": (
                    None if rx.frequency_per_day is None else _dec(rx.frequency_per_day)
                ),
                "duration_days": rx.duration_days,
                "as_needed": rx.as_needed,
                "instructions": rx.instructions,
                "quantity": int(line.quantity),
                "state": _dispense_state(line),
            }
        )
    since = timezone.now() - timedelta(days=30)
    open_lab = (
        ServiceLine.objects.filter(
            visit__patient_id__in=files,
            kind="lab",
            ordered_at__gte=since,
            fulfilment_status__in=[FulfilmentStatus.PENDING, FulfilmentStatus.IN_PROGRESS],
        )
        .select_related("service")
        .order_by("-ordered_at", "-id")
    )
    tests = {
        t.service_id: t
        for t in LabTest.objects.filter(service_id__in=[ln.service_id for ln in open_lab])
    }
    instructions = []
    for line in open_lab:
        test = tests.get(line.service_id)
        if test is None or not (test.instructions_ar or test.instructions_en):
            continue
        instructions.append(
            {
                "line_id": line.pk,
                "test_name_ar": line.service.name_ar,
                "test_name_en": line.service.name_en,
                "instructions_ar": test.instructions_ar,
                "instructions_en": test.instructions_en,
                "ordered_at": line.ordered_at,
            }
        )
    return {"visits": list(visits_out.values()), "lab_instructions": instructions}


# --- invoices, receipts, balance -----------------------------------------------------------


def _approved_invoices(files: Iterable[int]) -> QuerySet[Invoice]:
    return Invoice.objects.filter(
        patient_id__in=list(files), status=DocumentStatus.APPROVED
    ).select_related("visit")


def _invoice_json(inv: Invoice, pos: Any) -> dict[str, Any]:
    return {
        "id": inv.pk,
        "number": inv.number or "",
        "date": timezone.localdate(inv.approved_at) if inv.approved_at else None,
        "visit_number": inv.visit.number,
        "patient_due": _m(pos.patient_due),
        "paid": _m(pos.applied),
        "outstanding": _m(pos.outstanding),
    }


def invoices(principal: PortalPrincipal) -> list[dict[str, Any]]:
    rows = list(
        _approved_invoices(principal.file_ids()).order_by("-approved_at", "-id")[:_RECENT_LIMIT]
    )
    positions = billing.invoice_positions(rows)
    return [_invoice_json(inv, positions[inv.pk]) for inv in rows]


def invoice_detail(principal: PortalPrincipal, invoice_id: int) -> dict[str, Any]:
    """Raises: Invoice.DoesNotExist (not the person's approved invoice: 404)."""
    inv = _approved_invoices(principal.file_ids()).get(pk=invoice_id)
    pos = billing.invoice_position(inv)
    return {
        **_invoice_json(inv, pos),
        "center": _center(),
        "lines": [
            {
                "description_ar": il.description_ar,
                "description_en": il.description_en,
                "quantity": int(il.quantity),
                "patient_share": _m(il.patient_share),
            }
            for il in inv.lines.filter(frozen=True).order_by("line_no")
        ],
        "receipts": [
            {
                "id": p.pk,
                "number": p.number,
                "date": timezone.localdate(p.created_at),
                "amount": _m(a),
            }
            for p, a in _receipts_of(inv)
        ],
    }


def _receipts_of(inv: Invoice) -> list[tuple[Payment, Decimal]]:
    totals: dict[int, Decimal] = {}
    for payment_id, amount in Allocation.objects.filter(invoice=inv).values_list(
        "payment_id", "amount"
    ):
        totals[payment_id] = totals.get(payment_id, ZERO) + amount
    shown = {pid: amt for pid, amt in totals.items() if amt != 0}
    rows = Payment.objects.filter(pk__in=shown, reversal_of__isnull=True).order_by(
        "created_at", "id"
    )
    return [(p, shown[p.pk]) for p in rows]


def _receipt_rows(files: Iterable[int]) -> QuerySet[Payment]:
    # Reversal rows are the center's own bookkeeping; the original then shows as void.
    return Payment.objects.filter(patient_id__in=list(files), reversal_of__isnull=True)


def _receipt_json(p: Payment, reversed_ids: set[int]) -> dict[str, Any]:
    return {
        "id": p.pk,
        "number": p.number,
        "date": timezone.localdate(p.created_at),
        "amount": _m(p.amount),
        "method": p.method,
        "status": str(
            dportal.public_receipt_status(
                Verification(p.verification), reversed_=p.pk in reversed_ids, is_reversal=False
            )
        ),
    }


def _reversed(ids: Iterable[int]) -> set[int]:
    return set(
        Payment.objects.filter(reversal_of_id__in=list(ids)).values_list(
            "reversal_of_id", flat=True
        )
    )


def receipts(principal: PortalPrincipal) -> list[dict[str, Any]]:
    rows = list(_receipt_rows(principal.file_ids()).order_by("-created_at", "-id")[:_RECENT_LIMIT])
    reversed_ids = _reversed(p.pk for p in rows)
    return [_receipt_json(p, reversed_ids) for p in rows]


def receipt_detail(principal: PortalPrincipal, payment_id: int) -> dict[str, Any]:
    """Raises: Payment.DoesNotExist (not the person's receipt: 404)."""
    p = _receipt_rows(principal.file_ids()).get(pk=payment_id)
    per_invoice: dict[int, Decimal] = {}
    for inv_id, amount in Allocation.objects.filter(payment=p).values_list("invoice_id", "amount"):
        per_invoice[inv_id] = per_invoice.get(inv_id, ZERO) + amount
    numbers = dict(
        Invoice.objects.filter(pk__in=[k for k, v in per_invoice.items() if v != 0]).values_list(
            "pk", "number"
        )
    )
    applied = sum((v for v in per_invoice.values()), ZERO)
    return {
        **_receipt_json(p, _reversed([p.pk])),
        "center": _center(),
        "invoices": [
            {"id": inv_id, "number": numbers[inv_id] or "", "amount": _m(per_invoice[inv_id])}
            for inv_id in sorted(numbers)
        ],
        "to_credit": _m(max(p.amount - applied, ZERO)),
    }


def balance(principal: PortalPrincipal) -> dict[str, Any]:
    """What the person owes and holds (every merged file counts, FEATURES 1.5)."""
    b = payments.patient_balance(principal.person())
    return {
        "outstanding": _m(b.outstanding),
        "credit": _m(b.spendable),
        "pending": _m(b.pending),
        "open_invoices": len(b.invoices),
    }


# --- visits: the patient's timeline (plan section 5, public site Phase 5) -------------------


def _visit_rows(files: Iterable[int]) -> QuerySet[Visit]:
    return Visit.objects.filter(patient_id__in=list(files)).select_related(
        "department", "doctor__user"
    )


def _visit_head(v: Visit) -> dict[str, Any]:
    doctor = v.doctor
    return {
        "id": v.pk,
        "number": v.number,
        "opened_at": v.created_at,
        "closed_at": v.closed_at if v.status != "open" else None,
        "status": v.status,
        "display_status": visit_display(v.status),
        "department_ar": v.department.name_ar if v.department else "",
        "department_en": v.department.name_en if v.department else "",
        "doctor": _names(doctor.user) if doctor is not None else None,
    }


def visit_list(principal: PortalPrincipal) -> list[dict[str, Any]]:
    """The person's visits, newest first (the way into each timeline)."""
    rows = _visit_rows(principal.file_ids()).order_by("-created_at", "-id")[:_RECENT_LIMIT]
    return [_visit_head(v) for v in rows]


def _line_json(
    line: ServiceLine, *, published: set[int], awaiting: Collection[int]
) -> dict[str, Any]:
    authorization = line.authorization
    shown = order_display(
        billing=line.billing_status,
        fulfilment=line.fulfilment_status,
        authorized=authorization is not None and authorization.revoked_at is None,
        is_lab=line.kind == "lab",
        result_published=line.pk in published,
        awaiting_confirmation=line.pk in awaiting,
    )
    return {
        "line_id": line.pk,
        "kind": line.kind,
        "name_ar": line.service.name_ar,
        "name_en": line.service.name_en,
        "quantity": int(line.quantity),
        "ordered_at": line.ordered_at,
        "performed_at": line.performed_at,
        "display_status": shown,
        # The result page answers only for an approved version (the same set).
        "result_line_id": line.pk if shown == "result_published" else None,
    }


def _pending_applied(invoice_ids: list[int]) -> dict[int, Decimal]:
    """Money still waiting for the bank's confirmation applied to each invoice."""
    totals: dict[int, Decimal] = {}
    for inv_id, amount in Allocation.objects.filter(
        invoice_id__in=invoice_ids,
        payment__verification=PaymentVerification.PENDING,
        payment__reversal_of__isnull=True,
    ).values_list("invoice_id", "amount"):
        totals[inv_id] = totals.get(inv_id, ZERO) + amount
    return totals


def visit_timeline(principal: PortalPrincipal, visit_id: int) -> dict[str, Any]:
    """One visit as the patient lives it: the booking it came from, the arrival, each order
    in the patient's words (no prices; a lab line reads "result published" only once an
    approved version exists), the invoices of the visit (the patient's share, paid,
    outstanding, waiting for the bank) and the end of the visit.

    Raises: Visit.DoesNotExist (not the person's visit: 404).
    """
    files = principal.file_ids()
    v = _visit_rows(files).get(pk=visit_id)
    now = timezone.now()
    booking = None
    appointment = (
        Appointment.objects.filter(pk=v.appointment_id, patient_id__in=files)
        .select_related("doctor__user", "doctor__department", "cancel_reason")
        .first()
        if v.appointment_id is not None
        else None
    )
    if appointment is not None:
        rules = core.booking_rules()
        row = _appointment_json(appointment, now=now, rules=rules)
        booking = {
            "id": row["id"],
            "starts_at": row["starts_at"],
            "display_status": row["display_status"],
            "doctor": row["doctor"],
        }
    lines = list(
        ServiceLine.objects.filter(visit=v)
        .select_related("service", "authorization")
        .order_by("ordered_at", "id")
    )
    published = set(
        _approved_versions(files)
        .filter(result_set__service_line__visit=v)
        .values_list("result_set__service_line_id", flat=True)
    )
    invoices_rows = list(_approved_invoices(files).filter(visit=v).order_by("approved_at", "id"))
    positions = billing.invoice_positions(invoices_rows)
    pending = _pending_applied([inv.pk for inv in invoices_rows])
    invoices_out = []
    for inv in invoices_rows:
        pos = positions[inv.pk]
        invoices_out.append(
            {
                **_invoice_json(inv, pos),
                "display_status": invoice_display(
                    patient_due=pos.patient_due,
                    outstanding=pos.outstanding,
                    pending_applied=pending.get(inv.pk, ZERO),
                ),
            }
        )
    awaiting = orders.awaiting_ids(lines)
    return {
        **_visit_head(v),
        "booking": booking,
        "orders": [_line_json(line, published=published, awaiting=awaiting) for line in lines],
        "invoices": invoices_out,
    }


# --- public center page --------------------------------------------------------------------


def _hhmm(value: Any) -> str:
    return f"{value:%H:%M}"


def public_logo_url(profile: CenterProfile) -> str | None:
    if not profile.logo.name:
        return None
    version = profile.updated_at.strftime("%Y%m%d%H%M%S%f") if profile.updated_at else "0"
    return f"/api/portal/center-logo?v={version}"


def center_identity() -> dict[str, Any]:
    """The center's name and logo for the staff sign-in and the portal header. Answers while
    the website is off (ADR 0029 H): nothing here goes beyond what a printed receipt shows."""
    profile = core.center_profile()
    return {
        "name_ar": profile.name_ar,
        "name_en": profile.name_en,
        "logo_url": public_logo_url(profile),
    }


def public_image(row: CenterMedia | None) -> dict[str, Any] | None:
    """An uploaded image as the website shows it; its URL carries its version (1 h cache)."""
    if row is None or not row.active:
        return None
    return {
        "id": row.pk,
        "url": f"/api/portal/center-media/{row.pk}?v={row.updated_at:%Y%m%d%H%M%S%f}",
        "alt_ar": row.alt_ar,
        "alt_en": row.alt_en,
        "width": row.width,
        "height": row.height,
    }


def _rows(rows: Any, keys: tuple[str, ...]) -> list[dict[str, str]]:
    return [{k: str(row.get(k, "")) for k in keys} for row in rows if isinstance(row, dict)]


def center_page() -> dict[str, Any]:
    """The public center page (no sign-in): identity always, then only the sections the
    center shows. Departments, doctors and clinic days are read from the same rows reception
    and booking use; a hidden department hides its doctors too. Never prices or other staff.

    Raises: DomainError ``SITE_DISABLED`` (404) while the center website is switched off.
    """
    core.require_site()
    profile = core.center_profile()
    page = core.center_page()
    today = timezone.localdate()
    hours = dcenter.parse_hours(page.hours) if page.show_hours else []
    status = dcenter.today_status(hours, timezone.localtime().replace(tzinfo=None))

    hidden_departments = set(page.hidden_department_ids)
    departments = [
        d
        for d in Department.objects.filter(active=True).order_by("sort_order", "code")
        if d.pk not in hidden_departments
    ]
    shown_departments = {d.pk for d in departments}

    doctors: list[dict[str, Any]] = []
    if page.show_doctors:
        current = (
            DoctorSchedule.objects.filter(active=True)
            .exclude(valid_from__gt=today)
            .exclude(valid_to__lt=today)
            .order_by("weekday", "start_time")
        )
        rows = (
            DoctorProfile.objects.filter(
                active=True,
                user__is_active=True,
                department_id__in=shown_departments,
                schedules__in=current,
            )
            .exclude(pk__in=page.hidden_doctor_ids)
            .select_related("user", "department", "photo")
            .prefetch_related(Prefetch("schedules", queryset=current, to_attr="current"))
            .distinct()
            .order_by("department__sort_order", "department__code", "user__username")
        )
        for doctor in rows:
            doctors.append(
                {
                    "id": doctor.pk,
                    "name_ar": doctor.user.display_name_ar,
                    "name_en": doctor.user.display_name_en,
                    "specialty_ar": doctor.specialty_ar,
                    "specialty_en": doctor.specialty_en,
                    "department_id": doctor.department_id,
                    "department_ar": doctor.department.name_ar,
                    "department_en": doctor.department.name_en,
                    "clinic_days": [
                        {
                            "weekday": s.weekday,
                            "starts": _hhmm(s.start_time),
                            "ends": _hhmm(s.end_time),
                        }
                        for s in doctor.current
                    ],
                    "qualifications_ar": doctor.qualifications_ar,
                    "qualifications_en": doctor.qualifications_en,
                    "bio_ar": doctor.bio_ar,
                    "bio_en": doctor.bio_en,
                    "photo": public_image(doctor.photo),
                }
            )

    announcements = []
    if page.show_announcements:
        announcements = [
            {
                "id": a.pk,
                "title_ar": a.title_ar,
                "title_en": a.title_en,
                "body_ar": a.body_ar,
                "body_en": a.body_en,
                "starts_on": a.starts_on,
                "ends_on": a.ends_on,
            }
            for a in core.list_announcements()
            if dcenter.announcement_visible(
                active=a.active, starts_on=a.starts_on, ends_on=a.ends_on, today=today
            )
        ]

    services: dict[int, list[dict[str, Any]]] = {}
    if page.show_departments and page.show_services:
        for service in catalog.public_services(shown_departments):
            services.setdefault(service.department_id or 0, []).append(
                {"id": service.pk, "name_ar": service.name_ar, "name_en": service.name_en}
            )

    media = [m for m in core.list_center_media() if m.active]
    hero = next((m for m in media if m.kind == CenterMediaKind.HERO), None)
    gallery = (
        [img for m in media if m.kind == CenterMediaKind.GALLERY if (img := public_image(m))]
        if page.show_about
        else []
    )
    insurance = (
        [{"id": p.pk, "name_ar": p.name_ar, "name_en": p.name_en} for p in catalog.public_payers()]
        if page.show_insurance
        else []
    )
    faq = (
        [
            {
                "id": f.pk,
                "question_ar": f.question_ar,
                "question_en": f.question_en,
                "answer_ar": f.answer_ar,
                "answer_en": f.answer_en,
            }
            for f in core.list_faq().filter(active=True)
        ]
        if page.show_faq
        else []
    )
    testimonials = (
        [
            {
                "id": t.pk,
                "text_ar": t.text_ar,
                "text_en": t.text_en,
                "author_ar": t.author_ar,
                "author_en": t.author_en,
            }
            for t in core.list_testimonials().filter(active=True, approved_at__isnull=False)
        ]
        if page.show_testimonials
        else []
    )
    policies = page.show_policies

    contact = page.show_contact
    return {
        "name_ar": profile.name_ar,
        "name_en": profile.name_en,
        "logo_url": public_logo_url(profile),
        "about_ar": page.about_ar if page.show_about else "",
        "about_en": page.about_en if page.show_about else "",
        "hours": dcenter.hours_json(hours),
        "today": (
            {
                "weekday": status.weekday,
                "state": status.state,
                "opens": _hhmm(status.opens) if status.opens else None,
                "closes": _hhmm(status.closes) if status.closes else None,
            }
            if status is not None
            else None
        ),
        "departments": (
            [
                {
                    "id": d.pk,
                    "name_ar": d.name_ar,
                    "name_en": d.name_en,
                    "services": services.get(d.pk, []),
                }
                for d in departments
            ]
            if page.show_departments
            else []
        ),
        "doctors": doctors,
        "announcements": announcements,
        "phone": profile.phone if contact else "",
        "phone_uri": dcenter.tel_uri(profile.phone) if contact else "",
        "whatsapp": page.whatsapp if contact else "",
        "email": page.email if contact else "",
        "address": profile.address if page.show_address else "",
        "directions_ar": page.directions_ar if page.show_address else "",
        "directions_en": page.directions_en if page.show_address else "",
        "maps_url": page.maps_url if page.show_address else "",
        "hero_title_ar": page.hero_title_ar,
        "hero_title_en": page.hero_title_en,
        "hero_text_ar": page.hero_text_ar,
        "hero_text_en": page.hero_text_en,
        "hero_image": public_image(hero),
        "gallery": gallery,
        "facilities": (
            _rows(page.facilities, ("name_ar", "name_en")) if page.show_facilities else []
        ),
        "reasons": _rows(page.reasons, ("title_ar", "title_en", "text_ar", "text_en")),
        "insurance": insurance,
        "faq": faq,
        "testimonials": testimonials,
        "accessibility_ar": page.accessibility_ar,
        "accessibility_en": page.accessibility_en,
        "privacy_ar": page.privacy_ar if policies else "",
        "privacy_en": page.privacy_en if policies else "",
        "cancellation_policy_ar": page.cancellation_policy_ar if policies else "",
        "cancellation_policy_en": page.cancellation_policy_en if policies else "",
    }
