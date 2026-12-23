"""The doctor share module's e2e builders (``apps/doctor_shares/e2e_fixtures.py``)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command

from apps.core.models import DoctorProfile, User
from apps.doctor_shares import engine
from apps.doctor_shares import services as shares
from apps.doctor_shares.models import DoctorStatement, ShareRule
from apps.payments.models import Payment, Shift

pytestmark = pytest.mark.django_db

D = Decimal


def run(name: str) -> dict[str, Any]:
    out = StringIO()
    call_command("e2e_fixture", name, params="{}", as_json=True, stdout=out)
    payload = json.loads(out.getvalue())
    assert payload["ok"] is True, payload
    result: dict[str, Any] = payload["result"]
    return result


def test_the_builders_make_last_months_work_without_touching_a_shift(settings: Any) -> None:
    settings.DEBUG = True
    call_command("seed_e2e", stdout=StringIO())

    made = run("doctor_share_case")
    month = date.fromisoformat(made["month"])
    doctor = DoctorProfile.objects.get(pk=made["doctor"]["id"])
    statement = shares.prepare_statement(
        doctor, month, actor=User.objects.get(username="accountant")
    )
    # 40% of the 10,000 ECG. The injection a nurse did waits for a person's answer.
    assert (statement.lines_total, statement.line_count) == (D("4000.00"), 1)
    before = engine.day_starts(shares.ds.next_day(statement.period_end))
    assert engine.unassigned(ShareRule.objects.all(), before=before).count() == 1

    screens = run("doctor_shares_screens")
    assert run("doctor_shares_screens") == screens
    approved = DoctorStatement.objects.get(pk=screens["approved"]["id"])
    assert (approved.status, approved.amount_due) == ("approved", D("4000.00"))
    assert DoctorStatement.objects.get(pk=screens["draft"]["id"]).status == "draft"
    assert not Shift.objects.exists()
    assert not Payment.objects.exists()
