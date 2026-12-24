"""e2e builders of the doctor share module (``manage.py e2e_fixture``, test databases only).

A statement is approved after its month, so the work is last month's: the builders run the
services with the center's clock standing on a day of that month. An insurer that pays
everything covers the patients (at a price list of its own that was in force then), so the
services are performed without a shift or a payment that another spec would see in its totals.
The rules end with the month: work the other specs do today earns nobody anything.

``doctor_share_case``: a new doctor on 40% of billed procedures, who performed an ECG (10,000)
last month, and an injection (2,000) a nurse marked as done. No statement yet.

``doctor_shares_screens``: the module's screens with data in them for the responsive matrix,
built once (idempotent): an approved statement, a draft, and a service without a doctor. The
approved statement's doctor also holds the admin role, so the same person can sign in and see
the doctor's own view.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from apps.catalog import services as catalog_services
from apps.catalog.models import (
    CoverageRule,
    CoverageRuleKind,
    Payer,
    PayerKind,
    PriceList,
    PriceListKind,
    PriceListVersion,
    Service,
)
from apps.core.e2e.fixtures import Json, Params, fixture, run_nested
from apps.core.management.commands.seed_e2e import E2E_PASSWORD
from apps.core.models import Department, DoctorProfile, Role, User, UserRole
from apps.core.services import require_permission
from apps.orders import services as orders
from apps.orders.models import ServiceLine

from . import services as shares
from .models import DoctorStatement, ShareRule, StatementStatus

PAYER = "SHRPAY"
CASH_LIST = "CASH"
PREFIX = "shrdoc"
SCREENS = {"approved": "shrscreen", "draft": "shrdraft"}
PERCENT = Decimal(40)


def _last_month() -> date:
    first = timezone.localdate().replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def _end(month: date) -> date:
    return (month + timedelta(days=31)).replace(day=1) - timedelta(days=1)


@contextmanager
def _clock(day: date, hour: int = 10) -> Generator[None]:
    moment = datetime.combine(day, time(hour), tzinfo=timezone.get_default_timezone())
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield


def _payer(month: date, actor: User) -> Payer:
    """An insurer that pays every line in full at the cash prices, since ``month`` began."""
    cash = catalog_services.effective_version(PriceList.objects.get(code=CASH_LIST), timezone.now())
    prices = catalog_services.version_prices(cash)
    plist, _ = PriceList.objects.get_or_create(
        code=PAYER,
        defaults={
            "name_ar": "أسعار تأمين نسب الأطباء",
            "name_en": "Doctor share insurance prices",
            "kind": PriceListKind.PAYER,
        },
    )
    if not PriceListVersion.objects.filter(price_list=plist).exists():
        with _clock(month, 0):
            catalog_services.create_version(
                plist, effective_from=month, prices=prices, actor=actor, note="Doctor share e2e"
            )
    payer, _ = Payer.objects.get_or_create(
        code=PAYER,
        defaults={
            "name_ar": "تأمين نسب الأطباء",
            "name_en": "Doctor share insurance",
            "kind": PayerKind.INSURANCE,
            "price_list": plist,
            "requires_card_number": False,
        },
    )
    CoverageRule.objects.get_or_create(
        payer=payer,
        service=None,
        service_kind="",
        defaults={"rule_kind": CoverageRuleKind.PERCENTAGE, "payer_percent": 100},
    )
    return payer


def _doctor(username: str, name_ar: str, name_en: str, *roles: str) -> DoctorProfile:
    """A general practitioner who can sign in (written like the base seed writes its doctors)."""
    user = User(
        username=username, full_name_ar=name_ar, full_name_en=name_en, must_change_password=False
    )
    user.set_password(E2E_PASSWORD)
    user.save()
    for code in ("doctor", *roles):
        UserRole.objects.create(user=user, role=Role.objects.get(code=code))
    return DoctorProfile.objects.create(
        user=user,
        department=Department.objects.get(code="GEN"),
        consultation_service=Service.objects.get(code="CONS-GEN"),
        specialty_ar="طب عام",
        specialty_en="General practice",
    )


def _worked(p: Params, doctor: DoctorProfile, month: date) -> Json:
    """The doctor's rule, and a visit of ``month``: an ECG they did, an injection a nurse did."""
    manager, nurse = p.user("manager", "manager"), p.user("nurse", "nurse")
    payer = _payer(month, p.user("admin", "admin"))
    require_permission(manager, "doctor_shares.manage_rules")
    shares.create_rule(
        actor=manager,
        doctor=doctor,
        service_kind="procedure",
        method="percent",
        percent=PERCENT,
        basis="billed",
        starts_on=month,
        ends_on=_end(month),
    )
    with _clock(month + timedelta(days=9)):
        patient = run_nested("patient", {"payer": payer.code})["patient"]
        visit = run_nested(
            "visit",
            {
                "patient": patient["id"],
                "doctor": doctor.user.username,
                "coverage": payer.code,
            },
        )["visit"]
        codes = ["PRC-ECG", "PRC-INJ"]
        run_nested(
            "order",
            {
                "visit": visit["id"],
                "items": [{"service": c} for c in codes],
                "as": doctor.user.username,
            },
        )
        run_nested("approve_invoice", {"visit": visit["id"], "services": codes})
        for code, actor in (("PRC-ECG", doctor.user), ("PRC-INJ", nurse)):
            require_permission(actor, "orders.perform_procedure")
            line = ServiceLine.objects.get(visit_id=visit["id"], service__code=code)
            orders.perform_line(line, actor)
    return {"patient": patient, "visit": visit}


def _doctor_json(doctor: DoctorProfile) -> Json:
    return {
        "id": doctor.pk,
        "username": doctor.user.username,
        "name_ar": doctor.user.full_name_ar,
        "name_en": doctor.user.full_name_en,
    }


@fixture(
    "doctor_share_case",
    summary=(
        "A new doctor on 40% of billed procedures last month, with an ECG (10,000) they "
        "performed and an injection (2,000) a nurse marked as done; no statement yet. Returns "
        "the doctor, the month, the patient and the visit."
    ),
    params=(),
)
def doctor_share_case(p: Params) -> Json:
    month = _last_month()
    n = User.objects.filter(username__startswith=PREFIX).count() + 1
    while User.objects.filter(username=f"{PREFIX}{n}").exists():
        n += 1
    doctor = _doctor(f"{PREFIX}{n}", f"د. نسبة {n}", f"Dr. Share {n}")
    made = _worked(p, doctor, month)
    return {"doctor": _doctor_json(doctor), "month": month.isoformat(), **made}


@fixture(
    "doctor_shares_screens",
    summary=(
        "Populated doctor share screens for the responsive matrix, built once (idempotent): an "
        "approved statement (its doctor also holds the admin role), a draft and a service "
        "without a doctor, all of last month. Returns the month and both statements."
    ),
    params=(),
)
def doctor_shares_screens(p: Params) -> Json:
    accountant, manager = p.actor("accountant"), p.user("manager", "manager")
    # Workers resolve their routes at the same time: one builds, the others read.
    list(User.objects.select_for_update().filter(pk=manager.pk).values_list("pk", flat=True))
    month = _last_month()
    out: Json = {"month": month.isoformat()}
    for key, username in SCREENS.items():
        doctor = DoctorProfile.objects.filter(user__username=username).first()
        if doctor is None:
            doctor = (
                _doctor(username, "د. سامية عبد الرحمن", "Dr. Samia Abdelrahman", "admin")
                if key == "approved"
                else _doctor(username, "د. معتز الخليفة", "Dr. Moataz Alkhalifa")
            )
            _worked(p, doctor, month)
        statement = DoctorStatement.objects.filter(doctor=doctor).order_by("pk").first()
        if statement is None:
            statement = shares.prepare_statement(doctor, month, actor=accountant)
        if key == "approved" and statement.status == StatementStatus.DRAFT:
            statement = shares.approve_statement(
                statement.pk, actor=manager, seen_net=statement.net
            )
        out[key] = {
            "id": statement.pk,
            "number": statement.number,
            "doctor": _doctor_json(doctor),
        }
    out["rules"] = ShareRule.objects.count()
    return out
