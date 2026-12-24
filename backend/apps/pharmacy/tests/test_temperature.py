"""The temperature log (ADR 0037): off until used, never edited, gaps visible, a person
decides."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.core.models import Notification, ReasonCode
from apps.core.tests import builders as b
from apps.ops import notify
from apps.pharmacy import services as ps
from apps.pharmacy import temperature as tp
from apps.pharmacy import temperature_queries as tq
from apps.pharmacy.models import BatchHold, TemperaturePoint, TemperatureReading, TemperatureReview
from apps.pharmacy.tests.test_batch_holds import hold, refused
from apps.pharmacy.tests.test_services import expiry, stock
from apps.reports import queries as reports

pytestmark = pytest.mark.django_db


@pytest.fixture
def pharmacist(make_user):
    return make_user(roles=["pharmacist"])


@pytest.fixture
def store():
    st = b.store("PHARM")
    st.allows_dispense = True
    st.save()
    return st


@pytest.fixture
def fridge(store, pharmacist) -> TemperaturePoint:
    return tp.create_point(
        actor=pharmacist,
        store=store,
        name_ar="ثلاجة الصيدلية",
        min_c=D("2"),
        max_c=D("8"),
        check_every_hours=12,
    )


def since(point: TemperaturePoint, hours: float) -> TemperaturePoint:
    """As if the place had been read for ``hours`` already."""
    TemperaturePoint.objects.filter(pk=point.pk).update(
        expected_since=timezone.now() - timedelta(hours=hours)
    )
    point.refresh_from_db()
    return point


def ago(hours: float) -> datetime:
    return timezone.now() - timedelta(hours=hours)


def read(point, actor, value, hours: float = 0, note="") -> TemperatureReading:
    return tp.record_reading(
        point,
        actor=actor,
        temperature_c=D(value),
        read_at=ago(hours) if hours else None,
        note=note,
    )


def alerts(kind: str) -> int:
    return Notification.objects.filter(kind=kind).count()


# --- off until used


def test_a_center_without_limits_hears_nothing(store, pharmacist) -> None:
    stock(b.item(storage="fridge"), store, 5, expiry(200))
    assert notify.scan()["temperature_reading_due"] == 0
    assert "temperature_excursions" not in {a.key for a in reports.dashboard().alerts}
    assert tq.points() == []


# --- places


def test_a_place_has_a_name_limits_and_an_interval(store, pharmacist, make_user) -> None:
    def create(actor=pharmacist, **kw):
        values = {"store": store, "name_en": "Fridge", "min_c": D(2), "max_c": D(8), **kw}
        return tp.create_point(actor=actor, **values)

    with pytest.raises(PermissionDenied):
        create(actor=make_user(roles=["nurse"]))
    assert refused(lambda: create(name_en=" ")).code == "NAME_REQUIRED"
    assert refused(lambda: create(min_c=D(8), max_c=D(2))).code == "TEMPERATURE_LIMITS_INVALID"
    assert refused(lambda: create(max_c=D("8.55"))).code == "TEMPERATURE_INVALID"
    assert refused(lambda: create(check_every_hours=0)).code == "CHECK_INTERVAL_INVALID"
    point = create()
    assert (point.name_ar, point.name_en) == ("Fridge", "Fridge")
    assert point.expected_since is None
    # Without an interval nobody is late, however long nobody reads it.
    TemperaturePoint.objects.update(created_at=ago(900))
    assert tp.overdue_points() == []


def test_changing_limits_does_not_rewrite_the_past(fridge, pharmacist) -> None:
    read(fridge, pharmacist, "9.0")
    tp.update_point(
        fridge,
        actor=pharmacist,
        name_ar=fridge.name_ar,
        name_en=fridge.name_en,
        storage="fridge",
        min_c=D(2),
        max_c=D(15),
        check_every_hours=12,
        active=True,
    )
    assert len(tp.open_breaches(fridge.pk)) == 1
    read(fridge, pharmacist, "9.0")
    (reading, old) = tq.log(fridge.pk, days=1)["readings"]
    assert (reading["breach"], reading["max_c"]) == (None, "15.0")
    assert (old["breach"], old["max_c"]) == ("above", "8.0")


def test_a_place_no_longer_read_is_quiet_and_starts_afresh(fridge, pharmacist) -> None:
    def update(active: bool) -> None:
        tp.update_point(
            fridge,
            actor=pharmacist,
            name_ar=fridge.name_ar,
            name_en=fridge.name_en,
            storage="fridge",
            min_c=D(2),
            max_c=D(8),
            check_every_hours=12,
            active=active,
        )

    since(fridge, 100)
    assert len(tp.overdue_points()) == 1
    update(False)
    assert tp.overdue_points() == []
    assert refused(lambda: read(fridge, pharmacist, "5")).code == "TEMPERATURE_POINT_INACTIVE"
    assert tq.log(fridge.pk, days=7)["gaps"] == []
    update(True)
    assert tp.overdue_points() == []


# --- readings


def test_who_and_when_are_the_servers(fridge, pharmacist, make_user) -> None:
    with pytest.raises(PermissionDenied):
        read(fridge, make_user(roles=["manager"]), "5")
    now = read(fridge, pharmacist, "5.5")
    assert (now.recorded_by, now.read_at, tp.is_late(now)) == (pharmacist, now.recorded_at, False)
    late = read(fridge, pharmacist, "6", hours=9, note="from the paper sheet")
    assert tp.is_late(late)
    assert late.recorded_at - late.read_at > timedelta(hours=8)
    assert refused(lambda: read(fridge, pharmacist, "5", hours=-1)).code == "READING_IN_FUTURE"
    assert refused(lambda: read(fridge, pharmacist, "5", hours=800)).code == "READING_TOO_OLD"
    assert refused(lambda: read(fridge, pharmacist, "500")).code == "TEMPERATURE_INVALID"


def test_a_reading_never_changes(fridge, pharmacist) -> None:
    r = read(fridge, pharmacist, "5")
    qs = TemperatureReading.objects.filter(pk=r.pk)
    b.db_rejects(lambda: qs.update(temperature_c=D("4")), match="pgtrigger")
    b.db_rejects(lambda: qs.delete(), match="pgtrigger")
    b.db_rejects(
        lambda: TemperatureReading.objects.create(
            point=fridge,
            temperature_c=5,
            min_c=2,
            max_c=8,
            read_at=ago(-1),
            recorded_at=timezone.now(),
            recorded_by=pharmacist,
        ),
        match="pharmacy_reading_not_in_future",
    )


def test_a_wrong_reading_is_answered_by_a_new_one(fridge, store, pharmacist) -> None:
    typed = read(fridge, pharmacist, "55", hours=2)  # 5.5 was meant
    assert tp.point_states()[0].open_breaches == 1

    def correct(reading, value="5.5", note="typed without the point"):
        return tp.correct_reading(reading, actor=pharmacist, temperature_c=D(value), note=note)

    assert refused(lambda: correct(typed, note=" ")).code == "REASON_REQUIRED"
    right = correct(typed)
    assert (right.read_at, right.max_c) == (typed.read_at, typed.max_c)
    # Only the last word counts, and both stay in the log.
    state = tp.point_states()[0]
    assert (state.open_breaches, state.last) == (0, right)
    rows = {r["id"]: r for r in tq.log(fridge.pk, days=1)["readings"]}
    assert (rows[typed.pk]["corrected"], rows[right.pk]["corrected"]) == (True, False)
    assert rows[right.pk]["corrects_id"] == typed.pk
    assert refused(lambda: correct(typed)).code == "READING_ALREADY_CORRECTED"
    again = correct(right, "5.6", "looked again")
    assert tp.point_states()[0].last == again
    # The first was entered two hours after it was taken: so its corrections are late as well.
    assert [r["late"] for r in tq.log(fridge.pk, days=1)["readings"]] == [True, True, True]

    other = tp.create_point(
        actor=pharmacist, store=store, name_en="Freezer", min_c=D(-25), max_c=D(-15)
    )
    b.db_rejects(
        lambda: TemperatureReading.objects.create(
            point=other,
            temperature_c=5,
            min_c=-25,
            max_c=-15,
            read_at=typed.read_at,
            recorded_at=timezone.now(),
            recorded_by=pharmacist,
            corrects=again,
            note="x",
        ),
        match="READING_CORRECTION_INVALID",
    )


def test_correcting_a_reading_made_on_time_is_not_late(fridge, pharmacist) -> None:
    r = read(fridge, pharmacist, "5")
    fixed = tp.correct_reading(r, actor=pharmacist, temperature_c=D("4"), note="misread")
    assert not tp.is_late(fixed)


# --- gaps


def test_a_power_cut_leaves_a_visible_gap(fridge, pharmacist) -> None:
    since(fridge, 72)
    for hours in (71, 60, 48, 9):
        read(fridge, pharmacist, "5", hours=hours)
    log = tq.log(fridge.pk, days=7)
    (gap,) = log["gaps"]
    assert (gap["end"] - gap["start"]) // timedelta(hours=1) == 39
    assert not gap["open"]
    assert tp.overdue_points() == []
    due = log["point"]["due_at"]
    assert timedelta(hours=2) < due - timezone.now() < timedelta(hours=4)
    # The gap is still told when the log starts inside it.
    assert len(tq.log(fridge.pk, days=1)["gaps"]) == 1


def test_nobody_reading_is_told_once_a_day(fridge, pharmacist) -> None:
    since(fridge, 20)
    assert notify.scan()["temperature_reading_due"] == 1
    assert notify.scan()["temperature_reading_due"] == 0
    (state,) = tp.overdue_points()
    assert state.gap is not None
    assert state.gap.open
    # A late entry shows somebody did look, and closes the gap.
    read(fridge, pharmacist, "5", hours=3)
    assert tp.overdue_points() == []


# --- excursions


@pytest.fixture
def cold(store):
    """Two cold batches, one of room temperature, and one cold batch of another store."""
    insulin, vaccine = b.item(storage="fridge"), b.item(storage="fridge")
    elsewhere = b.store("ELSE")
    return {
        "insulin": stock(insulin, store, 10, expiry(100), "INS"),
        "vaccine": stock(vaccine, store, 5, expiry(200), "VAC"),
        "tablets": stock(b.item(storage="room"), store, 50, expiry(200), "TAB"),
        "elsewhere": stock(insulin, elsewhere, 7, expiry(150), "ELSE"),
        "empty": stock(insulin, store, 0, expiry(120), "EMPTY"),
    }


def test_an_excursion_only_proposes(fridge, cold, pharmacist) -> None:
    assert alerts("temperature_excursion") == 0
    read(fridge, pharmacist, "8")
    assert alerts("temperature_excursion") == 0
    hot = read(fridge, pharmacist, "14.5")
    read(fridge, pharmacist, "15")
    assert alerts("temperature_excursion") == 1  # one alert until somebody decides
    assert not BatchHold.objects.exists()
    offer = tq.affected(fridge.pk)
    assert [x["batch_no"] for x in offer["batches"]] == ["INS", "VAC"]
    assert offer["other_storage"] == 1
    assert [x["temperature_c"] for x in offer["breaches"]] == ["14.5", "15.0"]
    assert offer["breaches"][0]["id"] == hot.pk
    (alert,) = [a for a in reports.dashboard().alerts if a.key == "temperature_excursions"]
    assert alert.count == 1


def test_a_person_confirms_what_is_held(fridge, cold, store, pharmacist, make_user) -> None:
    read(fridge, pharmacist, "14")
    through = tq.affected(fridge.pk)["through_id"]

    def review(*batches, note="", actor=pharmacist, through_id=through):
        return tp.review_point(
            fridge,
            actor=actor,
            batch_ids=[cold[x].pk for x in batches],
            through_id=through_id,
            note=note,
        )

    with pytest.raises(PermissionDenied):
        review("insulin", "vaccine", actor=make_user(roles=["cashier"]))
    assert refused(lambda: review("insulin")).code == "REASON_REQUIRED"
    assert refused(lambda: review("insulin", "tablets")).code == "BATCH_NOT_AFFECTED"
    assert refused(lambda: review("insulin", "vaccine", through_id=0)).code == "READING_UNKNOWN"
    assert not TemperatureReview.objects.exists()

    # What came in while they were deciding stays open.
    read(fridge, pharmacist, "13")
    result, placed = review("insulin", note="the vaccine keeps for a day, says its leaflet")
    assert [(h.batch_id, h.store_id, h.review_id) for h in placed] == [
        (cold["insulin"].pk, store.pk, result.pk)
    ]
    assert placed[0].reason_code.code == "TEMPERATURE"
    assert refused(lambda: ps.suggest_batches(cold["insulin"].item, store, 1)).code == (
        "BATCH_ON_HOLD"
    )
    assert ps.suggest_batches(cold["vaccine"].item, store, 1)
    assert tp.point_states()[0].open_breaches == 1

    offer = tq.affected(fridge.pk)
    assert [x["hold"] is None for x in offer["batches"]] == [False, True]
    review("vaccine", through_id=offer["through_id"])
    assert tp.point_states()[0].open_breaches == 0
    log = tq.log(fridge.pk, days=1)
    assert [(r["decision"], r["held"]) for r in log["reviews"]] == [("held", 1), ("held", 1)]
    # The next excursion is told again.
    read(fridge, pharmacist, "12")
    assert alerts("temperature_excursion") == 2


def test_holding_nothing_is_a_decision_with_a_reason(fridge, cold, pharmacist) -> None:
    hot = read(fridge, pharmacist, "9")

    def nothing(note):
        return tp.review_point(fridge, actor=pharmacist, batch_ids=[], through_id=hot.pk, note=note)

    assert refused(lambda: nothing(" ")).code == "REASON_REQUIRED"
    review, placed = nothing("door open while loading, ten minutes")
    assert (review.decision, placed) == ("not_held", [])
    assert tp.point_states()[0].open_breaches == 0
    b.db_rejects(
        lambda: TemperatureReview.objects.filter(pk=review.pk).update(note="x"), match="pgtrigger"
    )


def test_a_gap_may_be_reviewed_without_any_reading(fridge, cold, pharmacist) -> None:
    since(fridge, 40)
    review, placed = tp.review_point(
        fridge,
        actor=pharmacist,
        batch_ids=[cold["insulin"].pk, cold["vaccine"].pk],
        through_id=None,
    )
    assert (review.through, len(placed)) == (None, 2)


def test_what_is_already_held_is_not_held_twice(fridge, cold, pharmacist) -> None:
    hold(cold["insulin"], pharmacist)
    hot = read(fridge, pharmacist, "9")
    args = {"actor": pharmacist, "through_id": hot.pk}
    err = refused(lambda: tp.review_point(fridge, batch_ids=[cold["insulin"].pk], **args))
    assert err.code == "BATCH_NOT_AFFECTED"
    tp.review_point(fridge, batch_ids=[cold["vaccine"].pk], **args)
    assert BatchHold.objects.count() == 2


def test_a_retired_reason_still_marks_the_hold(fridge, cold, pharmacist) -> None:
    ReasonCode.objects.filter(category="batch_hold", code="TEMPERATURE").update(active=False)
    hot = read(fridge, pharmacist, "9")
    _, placed = tp.review_point(
        fridge,
        actor=pharmacist,
        batch_ids=[cold["insulin"].pk, cold["vaccine"].pk],
        through_id=hot.pk,
    )
    assert {h.reason_code.code for h in placed} == {"TEMPERATURE"}
