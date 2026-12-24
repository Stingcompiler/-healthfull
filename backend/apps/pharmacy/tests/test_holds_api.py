"""``/api/pharmacy/holds`` and ``/api/pharmacy/temperature`` (ADR 0037): shapes, codes, and who
may read which patients received a batch."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.core.models import RolePermission
from apps.core.tests import builders as b
from apps.pharmacy.tests.test_api import Ph, error, ok, ph
from apps.reports import queries as reports
from apps.reports.queries import Filters

__all__ = ["ph"]

pytestmark = pytest.mark.django_db

HOLDS = "/api/pharmacy/holds"
POINTS = "/api/pharmacy/temperature/points"


def place(ph: Ph, batch: Any, **extra: Any) -> dict[str, Any]:
    body = {"batch_id": batch.pk, "reason": "RECALLED", **extra}
    return dict(ok(ph.api.post(HOLDS, body), 201))


def test_a_hold_from_the_shelf_to_its_release(ph: Ph) -> None:
    near, far = ph.batch(30, 40, no="NEAR"), ph.batch(30, 400, no="FAR")
    options = ok(ph.api.get("/api/pharmacy/options"))
    assert {"TEMPERATURE", "RECALLED", "OTHER"} <= {
        r["code"] for r in options["reasons_batch_hold"]
    }
    assert "CHECKED" in {r["code"] for r in options["reasons_batch_release"]}

    (found,) = ok(ph.api.get("/api/pharmacy/batches?q=NEAR"))
    assert (found["batch_id"], found["on_hand"], found["held"]) == (near.pk, 30, False)
    assert [s["code"] for s in found["stores"]] == ["PHA"]

    error(ph.api.post(HOLDS, {"batch_id": near.pk, "reason": "OTHER"}), 409, "REASON_NOTE_REQUIRED")
    error(ph.api.post(HOLDS, {"batch_id": 10**9, "reason": "RECALLED"}), 404, "NOT_FOUND")
    held = place(ph, near, store_id=ph.store.pk, note="letter no. 7")
    assert (held["on_hand"], held["store"]["code"], held["release"]) == (30, "PHA", None)
    assert held["placed_by"]["username"] == "pharm"
    assert held["other_person_releases"] is True
    error(
        ph.api.post(HOLDS, {"batch_id": near.pk, "store_id": ph.store.pk, "reason": "RECALLED"}),
        409,
        "BATCH_ALREADY_HELD",
    )

    # The dispense screen: the held batch with its reason, the next one suggested.
    assert held["other_holds"] == 0
    line = ph.paid_line(5)
    screen = ok(ph.api.get(f"/api/pharmacy/queue/visits/{line.visit_id}?store_id={ph.store.pk}"))
    (shown,) = screen["lines"]
    assert shown["fefo"] == [{"batch_id": far.pk, "quantity": 5}]
    assert (shown["available"], shown["held"]) == (30, 30)
    assert shown["batches"][0]["hold"]["note"] == "letter no. 7"
    body = {
        "visit_id": line.visit_id,
        "store_id": ph.store.pk,
        "lines": [{"service_line_id": line.pk, "quantity": 5, "shown_batches": [near.pk]}],
    }
    refusal = error(ph.api.post("/api/pharmacy/dispenses", body), 409, "BATCH_ON_HOLD")
    assert refusal["details"]["batch_id"] == near.pk
    body["lines"][0]["shown_batches"] = [far.pk]
    given = ok(ph.api.post("/api/pharmacy/dispenses", body), 201)
    assert given["lines"][0]["batch_no"] == "FAR"

    url = f"{HOLDS}/{held['id']}"
    done = {"reason": "CHECKED", "note": "the supplier confirmed it"}
    error(ph.api.post(f"{url}/release", done), 409, "HOLD_RELEASE_SELF")
    assert ok(ph.manager.api.get(url))["other_person_releases"] is False
    released = ok(ph.manager.api.post(f"{url}/release", done))
    assert released["release"]["released_by"]["username"] == "mgr"
    assert released["on_hand"] == 0
    error(ph.manager.api.post(f"{url}/release", done), 409, "HOLD_ALREADY_RELEASED")

    assert ok(ph.api.get(f"{HOLDS}?status=active"))["count"] == 0
    assert ok(ph.api.get(f"{HOLDS}?status=released&q=NEAR"))["count"] == 1
    assert ok(ph.api.get(f"{HOLDS}?q=nothing"))["count"] == 0


def test_a_center_with_one_pharmacist_may_switch_the_second_person_off(ph: Ph, make_user) -> None:
    make_user("boss", roles=["admin"])
    from apps.core import services as core
    from apps.core.models import User

    core.update_policy(User.objects.get(username="boss"), hold_release_second_person=False)
    held = place(ph, ph.batch(5, 40))
    assert held["other_person_releases"] is False
    ok(
        ph.api.post(
            f"{HOLDS}/{held['id']}/release", {"reason": "HELD_IN_ERROR", "note": "wrong box"}
        )
    )


def test_the_recall_list_needs_the_right_to_see_patients(ph: Ph) -> None:
    batch = ph.batch(30, 40)
    line = ph.paid_line(5)
    ok(
        ph.api.post(
            "/api/pharmacy/dispenses",
            {
                "visit_id": line.visit_id,
                "store_id": ph.store.pk,
                "lines": [{"service_line_id": line.pk, "quantity": 5}],
            },
        ),
        201,
    )
    held = place(ph, batch)
    url = f"{HOLDS}/{held['id']}/recipients"
    (who,) = ok(ph.api.get(url))["recipients"]
    assert who["patient"]["id"] == line.visit.patient_id
    assert (who["given"], who["returned"], len(who["dispenses"])) == (5, 0, 1)
    # A doctor sees patients but not the pharmacy; without patients.view the pharmacist does not.
    refusal = error(ph.doctor.api.get(url), 403, "PERMISSION_DENIED")
    assert refusal["details"]["permission"] == "pharmacy.view"
    RolePermission.objects.create(
        role=ph.pharmacist.user.roles.get(), code="patients.view", allowed=False
    )
    refusal = error(ph.api.get(url), 403, "PERMISSION_DENIED")
    assert refusal["details"]["permission"] == "patients.view"
    assert ok(ph.api.get(f"{HOLDS}/{held['id']}"))["on_hand"] == 25


def test_the_log_of_a_fridge_and_its_review(ph: Ph) -> None:
    ph.item.storage = "fridge"
    ph.item.save()
    batch = ph.batch(30, 40, no="COLD")
    assert ok(ph.api.get(POINTS)) == []
    point = ok(
        ph.api.post(
            POINTS,
            {
                "store_id": ph.store.pk,
                "name_ar": "ثلاجة الأنسولين",
                "min_c": "2",
                "max_c": "8",
                "check_every_hours": 12,
            },
        ),
        201,
    )
    assert (point["min_c"], point["max_c"], point["last_reading"]) == ("2.0", "8.0", None)
    url = f"{POINTS}/{point['id']}"
    for bad in ("abc", "5.55", "", "5,5"):
        assert ph.api.post(f"{url}/readings", {"temperature_c": bad}).status_code == 422
    after = ok(ph.api.post(f"{url}/readings", {"temperature_c": "-3"}), 201)
    assert after["last_reading"]["breach"] == "below"
    # As the form sends it: the center's clock, without a zone.
    taken = timezone.localtime(timezone.now() - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:00")
    ok(ph.api.post(f"{url}/readings", {"temperature_c": "5.5", "read_at": taken}), 201)
    log = ok(ph.api.get(f"{url}/log?days=2"))
    late = datetime.fromisoformat(log["readings"][1]["read_at"])
    assert timedelta(hours=4.9) < timezone.now() - late < timedelta(hours=5.1)
    assert [(r["temperature_c"], r["late"]) for r in log["readings"]] == [
        ("-3.0", False),
        ("5.5", True),
    ]
    assert log["point"]["open_breaches"] == 1

    offer = ok(ph.api.get(f"{url}/affected"))
    assert [x["batch_no"] for x in offer["batches"]] == ["COLD"]
    review = {"through_id": offer["through_id"], "batch_ids": [], "note": ""}
    error(ph.api.post(f"{url}/review", review), 409, "REASON_REQUIRED")
    reviewed = ok(ph.api.post(f"{url}/review", {**review, "batch_ids": [batch.pk]}), 201)
    assert reviewed["open_breaches"] == 0
    (held,) = ok(ph.api.get(HOLDS))["items"]
    assert held["temperature_point"]["name_ar"] == "ثلاجة الأنسولين"
    assert ok(ph.api.get(f"{url}/log"))["reviews"][0]["held"] == 1

    wrong = log["readings"][0]["id"]
    fix = f"/api/pharmacy/temperature/readings/{wrong}/correct"
    assert ph.api.post(fix, {"temperature_c": "3"}).status_code == 422
    fixed = ok(ph.api.post(fix, {"temperature_c": "3", "note": "no minus sign"}), 201)
    assert fixed["last_reading"]["corrects_id"] == wrong
    error(ph.api.post(fix, {"temperature_c": "4", "note": "x"}), 409, "READING_ALREADY_CORRECTED")

    stopped = ok(
        ph.api.request(
            "PUT",
            url,
            {
                "name_ar": "ثلاجة",
                "name_en": "Fridge",
                "storage": "fridge",
                "min_c": "2",
                "max_c": "8",
                "check_every_hours": None,
                "active": False,
            },
        )
    )
    assert (stopped["active"], stopped["due_at"]) == (False, None)
    error(ph.api.post(f"{url}/readings", {"temperature_c": "5"}), 409, "TEMPERATURE_POINT_INACTIVE")


def test_a_nurse_may_be_asked_to_read_the_fridge_and_nothing_else(ph: Ph, make_user) -> None:
    from apps.payments.tests import api_kit as kit

    nurse = kit.actor(make_user, "night", "nurse")
    point = ok(
        ph.api.post(
            POINTS, {"store_id": ph.store.pk, "name_en": "Fridge", "min_c": "2", "max_c": "8"}
        ),
        201,
    )
    url = f"{POINTS}/{point['id']}"
    error(nurse.api.get(POINTS), 403, "PERMISSION_DENIED")
    for code in ("pharmacy.view_temperature", "pharmacy.record_temperature"):
        RolePermission.objects.create(role=nurse.user.roles.get(), code=code, allowed=True)
    assert len(ok(nurse.api.get(POINTS))) == 1
    ok(nurse.api.post(f"{url}/readings", {"temperature_c": "12"}), 201)
    error(nurse.api.get(f"{url}/affected"), 403, "PERMISSION_DENIED")
    error(nurse.api.get(HOLDS), 403, "PERMISSION_DENIED")


def test_reports_name_held_stock_only_while_there_is_any(ph: Ph) -> None:
    today = timezone.localdate()
    near = ph.batch(10, 40, no="NEAR")
    ph.batch(20, 400, no="FAR")
    filters = Filters(today, today, days=90)

    def value() -> Any:
        return reports.stock_valuation(Filters(today, today))

    def keys(report: Any, section: int) -> list[str]:
        return [c.key for c in report.sections[section].columns]

    before = value()
    assert "held" not in keys(before, 1)
    assert "held" not in keys(reports.stock_expiry(filters), 0)
    place(ph, near)
    after = value()
    metrics = {m.key: m.value for m in after.metrics}
    # Still owned: the value of the stock does not change, the part on hold is named.
    assert metrics["stock_value"] == {m.key: m.value for m in before.metrics}["stock_value"]
    assert str(metrics["held_value"]) == "25.00"
    assert after.sections[1].rows[0]["held"] == 10
    expiry = reports.stock_expiry(filters)
    assert expiry.sections[0].rows[0]["held"] == 10
    (alert,) = [a for a in reports.dashboard().alerts if a.key == "batches_on_hold"]
    assert (alert.count, str(alert.amount)) == (1, "25.00")


def test_a_store_kind_for_quarantine_reaches_the_screens(ph: Ph) -> None:
    quar = b.store("QUAR")
    quar.kind = "quarantine"
    quar.save()
    stores = ok(ph.api.get("/api/pharmacy/options"))["stores"]
    assert {s["code"]: s["kind"] for s in stores}["QUAR"] == "quarantine"
