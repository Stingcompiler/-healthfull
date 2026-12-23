"""``/api/doctor_shares`` and who may read it (ADR 0035)."""

from __future__ import annotations

import io
import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.core.management.commands.export_openapi import render_schema
from apps.core.models import DoctorProfile, Role, RolePermission
from apps.core.permissions import PERMISSIONS, effective_permissions
from apps.core.tests import builders as b
from apps.doctor_shares.models import DoctorStatement, ShareRule
from apps.doctor_shares.tests.scene import FEB, JAN, Center, at
from apps.ledger import services as ledger
from apps.ops import integrity
from apps.payments.tests import api_kit as kit
from apps.payments.tests import fin
from domain import ledger as dl

D = Decimal
pytestmark = pytest.mark.django_db
URL = "/api/doctor_shares"


@pytest.fixture
def c() -> Center:
    return Center()


@pytest.fixture
def accountant(make_user: Any) -> Any:
    return kit.actor(make_user, "acc", "accountant").api


@pytest.fixture
def manager(make_user: Any) -> Any:
    return kit.actor(make_user, "mgr", "manager").api


def _doctor(make_user: Any, username: str) -> tuple[DoctorProfile, Any]:
    actor = kit.actor(make_user, username, "doctor")
    return DoctorProfile.objects.create(user=actor.user, department=b.department()), actor.api


def _let_doctors_see_their_own() -> None:
    RolePermission.objects.update_or_create(
        role=Role.objects.get(code="doctor"),
        code="doctor_shares.view_own",
        defaults={"allowed": True},
    )


# --- who may -------------------------------------------------------------------------------


def test_default_roles() -> None:
    def roles(code: str) -> set[str]:
        return set(PERMISSIONS[f"doctor_shares.{code}"].default_roles)

    assert roles("view") == roles("prepare") == {"accountant", "manager", "admin"}
    assert roles("manage_rules") == roles("approve") == {"manager", "admin"}
    assert roles("view_own") == {"admin"}  # nobody else until the center says so


def test_a_doctor_sees_nothing_by_default(c: Center, make_user: Any) -> None:
    c.doctor, api = _doctor(make_user, "drx")
    c.rule("40")
    c.work("1000.00")
    statement = c.approved()
    assert not [p for p in effective_permissions(c.doctor.user) if p.startswith("doctor_shares.")]
    paths = [
        "options",
        "rules",
        "unassigned?month=2025-01-01",
        "month?month=2025-01-01",
        "mine",
        f"mine/{statement.pk}",
        f"mine/{statement.pk}/lines",
        f"statements/{statement.pk}",
        f"statements/{statement.pk}/lines",
        f"statements/{statement.pk}/export",
    ]
    for path in paths:
        kit.error(api.get(f"{URL}/{path}"), 403, "PERMISSION_DENIED")


def test_a_doctor_let_in_sees_only_their_own_approved_statements(c: Center, make_user: Any) -> None:
    c.doctor, api = _doctor(make_user, "drx")
    c.rule("40")
    c.work("1000.00")
    c.work("500.00", by=c.other)
    c.work("100.00", day=FEB)
    mine, theirs = c.approved(), c.approved(doctor=c.other)
    draft = c.draft(FEB)
    _let_doctors_see_their_own()

    page = kit.ok(api.get(f"{URL}/mine"))
    assert [row["id"] for row in page["items"]] == [mine.pk]
    detail = kit.ok(api.get(f"{URL}/mine/{mine.pk}"))
    assert (detail["net"], detail["is_own"]) == ("400.00", True)
    lines = kit.ok(api.get(f"{URL}/mine/{mine.pk}/lines"))
    assert [line["share"] for line in lines["items"]] == ["400.00"]
    for other in (theirs, draft):  # not even that it exists
        kit.error(api.get(f"{URL}/mine/{other.pk}"), 404, "NOT_FOUND")
        kit.error(api.get(f"{URL}/mine/{other.pk}/lines"), 404, "NOT_FOUND")
    for path in ("rules", "month?month=2025-01-01", f"statements/{mine.pk}", "options"):
        kit.error(api.get(f"{URL}/{path}"), 403, "PERMISSION_DENIED")


def test_the_permission_opens_no_price_anywhere_else(c: Center, make_user: Any) -> None:
    """Doctors still see no prices in the clinical screens: the code adds ``/mine`` and nothing
    else, and no clinical answer carries money."""
    doctor, _api = _doctor(make_user, "drx")
    before = effective_permissions(doctor.user)
    _let_doctors_see_their_own()
    after = effective_permissions(type(doctor.user).objects.get(pk=doctor.user_id))
    assert after - before == {"doctor_shares.view_own"}

    schema = json.loads(render_schema())
    components = schema["components"]["schemas"]

    def names(node: Any, seen: set[str]) -> set[str]:
        """Every property name an answer can carry, through its references."""
        found: set[str] = set()
        if isinstance(node, dict):
            ref = str(node.get("$ref", "")).rsplit("/", 1)[-1]
            if ref and ref not in seen:
                seen.add(ref)
                found |= names(components[ref], seen)
            found |= set(node.get("properties", {}))
            for value in node.values():
                found |= names(value, seen)
        elif isinstance(node, list):
            for value in node:
                found |= names(value, seen)
        return found

    share = {"share", "net_amount", "base_amount", "share_total", "percent", "amount_due"}
    for path, item in schema["paths"].items():
        if path.startswith(("/api/clinical/", "/api/orders/")):
            for op in item.values():
                ok = {k: v for k, v in op["responses"].items() if k.startswith("2")}
                assert not names(ok, set()) & share, path


# --- the whole way ---------------------------------------------------------------------------


def test_rules_through_the_api(c: Center, manager: Any, accountant: Any) -> None:
    options = kit.ok(accountant.get(f"{URL}/options"))
    assert {d["id"] for d in options["doctors"]} == {c.doctor.pk, c.other.pk}
    today = timezone.localdate()
    new: dict[str, Any] = {
        "service_kind": "procedure",
        "method": "percent",
        "percent": "٤٠",  # Arabic-Indic digits
        "basis": "collected",
        "starts_on": today.isoformat(),
    }
    kit.error(accountant.post(f"{URL}/rules", new), 403, "PERMISSION_DENIED")
    [rule] = kit.ok(manager.post(f"{URL}/rules", new), 201)
    assert (rule["percent"], rule["state"], rule["doctor"]) == ("40.00", "active", None)
    kit.error(manager.post(f"{URL}/rules", new), 409, "SHARE_RULE_OVERLAP")
    kit.error(
        manager.post(f"{URL}/rules", {**new, "service_kind": None}), 409, "SHARE_RULE_INVALID"
    )
    kit.error(manager.post(f"{URL}/rules", {**new, "doctor_id": 10**9}), 404, "NOT_FOUND")
    tomorrow = (today + timedelta(days=1)).isoformat()
    rows = kit.ok(
        manager.post(
            f"{URL}/rules", {**new, "percent": "45", "starts_on": tomorrow, "replace": True}
        ),
        201,
    )
    assert [(r["percent"], r["state"], r["ends_on"]) for r in rows] == [
        ("40.00", "active", today.isoformat()),
        ("45.00", "upcoming", None),
    ]
    kit.error(manager.request("DELETE", f"{URL}/rules/{rule['id']}"), 409, "SHARE_RULE_STARTED")
    rows = kit.ok(manager.request("DELETE", f"{URL}/rules/{rows[1]['id']}"))
    assert len(rows) == 1
    kit.error(
        manager.post(f"{URL}/rules/{rule['id']}/end", {"last_day": "2025-01-01"}),
        409,
        "SHARE_RULE_END_PAST",
    )


def test_from_unassigned_work_to_an_approved_statement(
    c: Center, manager: Any, accountant: Any
) -> None:
    c.rule("40")
    c.work("1000.00")
    line = c.work("500.00", by=c.nurse).lines.get().service_line
    month = {"month": "2025-01-15"}
    seen = kit.ok(accountant.get(f"{URL}/month?month=2025-01-15"))
    assert (seen["month"], seen["month_over"], seen["has_rules"]) == ("2025-01-01", True, True)
    assert (seen["unassigned_count"], seen["rows"]) == (1, [])

    [row] = kit.ok(accountant.get(f"{URL}/unassigned?month=2025-01-01"))["items"]
    assert (row["id"], row["performed_by"]["id"]) == (line.pk, c.nurse.pk)
    assert row["ordered_by"]["id"] == c.admin.pk
    assert not kit.ok(accountant.get(f"{URL}/unassigned?month=2025-01-01&kind=lab"))["items"]
    body = {"line_ids": [line.pk], "doctor_id": c.doctor.pk}
    assert kit.ok(accountant.post(f"{URL}/performers", body)) == {"recorded": 1}

    seen = kit.ok(accountant.post(f"{URL}/statements", month))
    [row] = seen["rows"]
    draft = row["statement"]
    assert (draft["status"], draft["net"], draft["line_count"]) == ("draft", "600.00", 2)
    assert (row["balance"], seen["unassigned_count"]) == ("0.00", 0)

    path = f"{URL}/statements/{draft['id']}"
    lines = kit.ok(accountant.get(f"{path}/lines?page_size=1"))
    assert (lines["count"], len(lines["items"])) == (2, 1)
    assert lines["items"][0]["original_statement"] is None
    kit.error(accountant.post(f"{path}/approve", {"seen_net": "600.00"}), 403, "PERMISSION_DENIED")
    kit.error(
        manager.post(f"{path}/approve", {"seen_net": "1.00"}), 409, "DOCTOR_STATEMENT_CHANGED"
    )
    done = kit.ok(manager.post(f"{path}/approve", {"seen_net": "600.00"}))
    assert (done["status"], done["amount_due"]) == ("approved", "600.00")
    assert done["number"].startswith("DRS-")
    assert sum(D(r["share"]) for r in done["by_service"]) == D(600)
    assert sum(D(r["center_amount"]) for r in done["by_service"]) == D(900)
    kit.error(accountant.request("DELETE", path), 409, "DOCTOR_STATEMENT_FROZEN")

    [row] = kit.ok(manager.get(f"{URL}/month?month=2025-01-01"))["rows"]
    assert row["balance"] == "600.00"
    assert integrity.run().ok


def test_preparing_one_doctor_says_why_not(c: Center, accountant: Any) -> None:
    body = {"month": "2025-01-01", "doctor_id": c.doctor.pk}
    kit.error(accountant.post(f"{URL}/statements", body), 409, "DOCTOR_STATEMENT_EMPTY")
    seen = kit.ok(accountant.post(f"{URL}/statements", {"month": "2025-01-01"}))
    assert (seen["has_rules"], seen["rows"]) == (False, [])
    c.rule("40")
    c.work("1000.00")
    statement = kit.ok(accountant.post(f"{URL}/statements", body))["rows"][0]["statement"]
    assert accountant.request("DELETE", f"{URL}/statements/{statement['id']}").status_code == 204
    assert not DoctorStatement.objects.exists()


def test_a_negative_statement_says_what_is_carried(c: Center, accountant: Any) -> None:
    c.rule("40")
    invoice = c.work("1000.00")
    january = c.approved()
    c.credits(invoice, day=FEB)
    february = c.approved(FEB)
    seen = kit.ok(accountant.get(f"{URL}/statements/{february.pk}"))
    assert seen["changes"] == {"lines": 1, "added": "0.00", "taken_back": "-400.00"}
    assert (seen["amount_due"], seen["carried_out"]) == ("0.00", "-400.00")
    assert seen["previous"]["number"] == january.number
    [line] = kit.ok(accountant.get(f"{URL}/statements/{february.pk}/lines"))["items"]
    assert line["original_statement"] == january.number


def test_the_workbook_holds_every_line_and_no_formula(c: Center, accountant: Any) -> None:
    from openpyxl import load_workbook

    c.rule("40")
    invoice = c.work("1000.00", "500.00")
    type(invoice.patient).objects.filter(pk=invoice.patient_id).update(
        full_name_en='=HYPERLINK("http://x")', full_name_ar=""
    )
    statement = c.approved()
    for language in ("ar", "en"):
        response = accountant.get(f"{URL}/statements/{statement.pk}/export?language={language}")
        assert response.status_code == 200
        assert f"{statement.number}-{language}.xlsx" in response["Content-Disposition"]
        book = load_workbook(io.BytesIO(response.content))
        sheet = book.worksheets[1]
        rows = list(sheet.iter_rows(min_row=4, values_only=True))
        assert [row[10] for row in rows] == [400, 200, 600]
        assert all(cell.data_type != "f" for row in sheet.iter_rows() for cell in row)


def test_the_report_adds_up_approved_statements_only(c: Center, manager: Any) -> None:
    c.rule("40")
    c.work("1000.00")
    c.work("500.00", by=c.other)
    c.approved()
    c.draft(doctor=c.other)
    url = "/api/reports/doctor_statements?date_from=2025-01-10&date_to=2025-01-31"
    report = kit.ok(manager.get(url))
    metrics = {m["key"]: m["value"] for m in report["metrics"]}
    assert metrics["doctor_shares"] == metrics["doctor_shares_owed"] == "400.00"
    assert metrics["doctor_drafts"] == 1
    sections = {s["key"]: s["rows"] for s in report["sections"]}
    assert [r["share"] for r in sections["by_doctor"]] == ["400.00"]
    assert [r["count"] for r in sections["by_service"]] == [1]
    assert len(sections["doctor_statements"]) == 2
    one = kit.ok(manager.get(f"{url}&user_id={c.other.user_id}"))
    assert len(one["sections"][2]["rows"]) == 1


def test_a_finance_reader_without_the_share_permission_does_not_get_the_report(
    make_user: Any,
) -> None:
    """A cashier supervisor reads finance reports, not what each doctor earns."""
    supervisor = kit.actor(make_user, "sup_shares", "cashier_supervisor").api
    assert supervisor.get("/api/reports/pending_transfers").status_code == 200
    for path in ("doctor_statements", "doctor_statements/export"):
        assert supervisor.get(f"/api/reports/{path}").status_code == 403, path


def test_a_payable_no_statement_explains_fails_the_integrity_check(c: Center) -> None:
    c.rule("40")
    c.work("1000.00")
    c.approved()
    assert integrity.run().ok
    ledger.post(dl.post_doctor_share(999_999, c.doctor.pk, D("5.00")))
    [result] = [r for r in integrity.run().results if r.name == "doctor_payables"]
    assert not result.ok
    assert f"doctor {c.doctor.pk}" in result.problems[0]


def test_nothing_changes_for_a_center_with_no_rules(c: Center, accountant: Any) -> None:
    c.work("1000.00")
    with at(FEB):
        seen = kit.ok(accountant.get(f"{URL}/month?month={JAN.isoformat()}"))
    assert (seen["has_rules"], seen["unassigned_count"], seen["rows"]) == (False, 0, [])
    assert not ShareRule.objects.exists()
    assert fin.ar_patient(fin.patient()) == 0
