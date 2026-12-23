"""The confirmed-money policy as the screens see it (ADR 0033): who waits, why, and who can
release them. Doctors and departments see no amounts."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import Policy
from apps.core.tests import builders as b
from apps.lab.models import LabTest
from apps.ops import integrity
from apps.orders.models import ServiceLine
from apps.payments import services as pay
from apps.payments.models import Bank
from apps.payments.tests import fin
from apps.payments.tests.api_kit import Actor, D, actor, error, ok
from apps.reports import queries as reports
from apps.reports.kit import Filters
from apps.visits import services as visits
from apps.visits.models import QueueEntry

pytestmark = pytest.mark.django_db

MONEY_KEYS = {"amount", "unit_price", "gross", "patient_share", "payer_share", "price", "total"}


def keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


@pytest.fixture
def desk(_reference_data: None, make_user: Any) -> SimpleNamespace:
    fin.seed()
    roles = {
        "cashier": "cashier",
        "sup": "cashier_supervisor",
        "manager": "manager",
        "doctor": "doctor",
        "nurse": "nurse",
        "pharmacist": "pharmacist",
        "tech": "lab_tech",
        "reception": "receptionist",
    }
    return SimpleNamespace(**{k: actor(make_user, k, role) for k, role in roles.items()})


@pytest.fixture
def ward(desk: SimpleNamespace) -> SimpleNamespace:
    """One visit with a drug, a lab test and a procedure, all paid by one bank transfer."""
    st = b.store()
    st.allows_dispense = True
    st.save()
    it = b.item()
    fin.set_price(it.service, "10.00")
    b.stock_move(b.batch(it, expiry=timezone.localdate() + timedelta(days=200)), st, "50")
    test = LabTest.objects.create(
        service=fin.priced("lab", "100.00"), code="CBC", sample_type="whole_blood"
    )
    v = fin.visit(doctor=None)
    drug, lab, procedure = fin.order(
        v, desk.doctor.user, (it.service, 2), test.service, fin.priced("procedure", "40.00")
    )
    inv = fin.invoice(v, desk.cashier.user)
    shift = pay.open_shift(desk.cashier.user, D("0.00"))
    payment = pay.record_payment(
        shift,
        v.patient,
        "bank_transfer",
        D("160.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-API",
        allocations=[(inv, D("160.00"))],
    )
    return SimpleNamespace(
        visit=v, inv=inv, payment=payment, store=st, drug=drug, lab=lab, procedure=procedure
    )


def _put(api: Any, body: dict[str, Any]) -> Any:
    return api.request("PUT", "/api/core/policy", body)


def policy_for(*kinds: str) -> None:
    Policy.load()
    Policy.objects.update(confirmed_money_kinds=sorted(kinds))


AWAITING = {
    "pharmacist": "/api/pharmacy/queue/awaiting-confirmation",
    "tech": "/api/lab/awaiting-confirmation",
    "nurse": "/api/orders/procedures/awaiting-confirmation",
}


def test_policy_is_read_and_saved_through_the_api(desk: SimpleNamespace) -> None:
    api = desk.manager.api
    body = ok(api.get("/api/core/policy"))
    assert body["confirmed_money_kinds"] == []
    fields = {k: v for k, v in body.items() if k not in ("updated_at", "updated_by")}
    saved = ok(_put(api, {**fields, "confirmed_money_kinds": ["lab", "drug"]}))
    assert saved["confirmed_money_kinds"] == ["drug", "lab"]
    older = {k: v for k, v in fields.items() if k != "confirmed_money_kinds"}
    assert ok(_put(api, older))["confirmed_money_kinds"] == ["drug", "lab"]
    error(
        _put(api, {**fields, "confirmed_money_kinds": ["bed"]}),
        422,
        "VALIDATION_ERROR",
    )
    error(_put(desk.cashier.api, fields), 403, "PERMISSION_DENIED")


def test_departments_list_what_waits_without_amounts(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    for who, url in AWAITING.items():
        assert ok(getattr(desk, who).api.get(url)) == []  # policy off
    policy_for("drug", "lab", "procedure")
    lines = {"pharmacist": ward.drug, "tech": ward.lab, "nurse": ward.procedure}
    for who, url in AWAITING.items():
        client: Actor = getattr(desk, who)
        [row] = ok(client.api.get(url))
        assert row["id"] == lines[who].pk
        assert row["visit_number"] == ward.visit.number
        assert row["paid_at"] is not None
        assert not keys(row) & MONEY_KEYS
        assert ok(client.api.get(f"{url}?q={ward.visit.patient.file_no}")) == [row]
        assert ok(client.api.get(f"{url}?q=nobody")) == []
        assert desk.cashier.api.get(url).status_code == 403
    assert ok(desk.pharmacist.api.get("/api/pharmacy/queue")) == []
    assert ok(desk.tech.api.get("/api/lab/worklist"))["items"] == []
    assert ok(desk.nurse.api.get("/api/orders/procedures")) == []


def test_refusals_carry_the_reason(desk: SimpleNamespace, ward: SimpleNamespace) -> None:
    policy_for("drug", "lab", "procedure")
    error(
        desk.pharmacist.api.post(
            "/api/pharmacy/dispenses",
            {
                "visit_id": ward.visit.pk,
                "store_id": ward.store.pk,
                "lines": [{"service_line_id": ward.drug.pk, "quantity": 2}],
            },
        ),
        409,
        "LINE_AWAITING_CONFIRMATION",
    )
    error(
        desk.nurse.api.post(f"/api/orders/procedures/{ward.procedure.pk}/done", {"note": ""}),
        409,
        "LINE_AWAITING_CONFIRMATION",
    )


def test_the_doctor_reads_waiting_and_no_amount(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    url = f"/api/orders/visits/{ward.visit.pk}/lines"
    assert {r["status"] for r in ok(desk.doctor.api.get(url))} == {"paid"}
    policy_for("lab")
    rows = ok(desk.doctor.api.get(url))
    assert {r["kind"]: r["status"] for r in rows} == {
        "drug": "paid",
        "lab": "awaiting_confirmation",
        "procedure": "paid",
    }
    assert not keys(rows) & MONEY_KEYS


def test_the_cashier_and_reception_see_which_lines_wait(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    def waiting(rows: list[dict[str, Any]], key: str) -> set[int]:
        return {r[key] for r in rows if r["awaiting_confirmation"]}

    invoice = f"/api/billing/invoices/{ward.inv.pk}"
    visit = f"/api/visits/{ward.visit.pk}"
    assert waiting(ok(desk.cashier.api.get(invoice))["lines"], "service_line_id") == set()
    policy_for("drug", "procedure")
    expected = {ward.drug.pk, ward.procedure.pk}
    assert waiting(ok(desk.cashier.api.get(invoice))["lines"], "service_line_id") == expected
    assert waiting(ok(desk.reception.api.get(visit))["lines"], "id") == expected


def test_the_confirmer_finds_first_the_transfers_someone_waits_for(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    advance = pay.record_payment(  # an older advance nobody waits for
        fin.some(pay.current_shift(desk.cashier.user)),
        fin.patient(),
        "qr",
        D("5.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-ADVANCE",
    )
    payment = ward.payment.pk
    url = "/api/payments/transfers"
    body = ok(desk.sup.api.get(url))
    assert [r["payment"]["id"] for r in body["items"]] == [payment, advance.pk]  # oldest first
    assert [r["waiting_lines"] for r in body["items"]] == [[], []]  # policy off
    later = pay.record_payment(
        fin.some(pay.current_shift(desk.cashier.user)),
        fin.patient(),
        "qr",
        D("5.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-LATER",
    )
    extra = fin.order(ward.visit, desk.doctor.user, fin.priced("lab", "10.00"))
    inv = fin.invoice(ward.visit, desk.cashier.user, extra)
    urgent = pay.record_payment(
        fin.some(pay.current_shift(desk.cashier.user)),
        ward.visit.patient,
        "qr",
        D("10.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-URGENT",
        allocations=[(inv, D("10.00"))],
    )
    policy_for("drug", "lab")
    rows = ok(desk.sup.api.get(url))["items"]
    assert [r["payment"]["id"] for r in rows] == [payment, urgent.pk, advance.pk, later.pk]
    assert [[ln["id"] for ln in r["waiting_lines"]] for r in rows] == [
        [ward.drug.pk, ward.lab.pk],
        [extra[0].pk],
        [],
        [],
    ]
    # Confirming releases them for the next poll of the pharmacy and the lab.
    ok(desk.sup.api.post(f"/api/payments/payments/{payment}/confirm", {"note": "seen"}))
    assert ok(desk.pharmacist.api.get(AWAITING["pharmacist"])) == []
    [queued] = ok(desk.pharmacist.api.get("/api/pharmacy/queue"))
    assert [ln["id"] for ln in queued["lines"]] == [ward.drug.pk]


def test_perform_first_screen_offers_the_waiting_lines(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    url = f"/api/orders/perform-first/visits/{ward.visit.pk}"
    rows = ok(desk.manager.api.get(url))["lines"]
    assert not any(r["authorizable"] for r in rows)
    policy_for("procedure")
    rows = ok(desk.manager.api.get(url))["lines"]
    assert [r["id"] for r in rows if r["authorizable"] and r["awaiting_confirmation"]] == [
        ward.procedure.pk
    ]
    ok(
        desk.manager.api.post(
            "/api/orders/perform-first",
            {"line_ids": [ward.procedure.pk], "kind": "emergency", "reason": "EMERGENCY"},
        ),
        201,
    )
    [row] = ok(desk.nurse.api.get("/api/orders/procedures"))
    assert (row["id"], row["authorized"]) == (ward.procedure.pk, True)


def test_the_board_tells_reception_why_a_token_waits(desk: SimpleNamespace) -> None:
    profile = b.doctor()
    profile.consultation_service = fin.priced("consultation", "50.00")
    profile.save()
    v = visits.create_visit(patient=b.patient(), actor=desk.reception.user, doctor=profile)
    inv = fin.invoice(v, desk.cashier.user)
    pay.record_payment(
        pay.open_shift(desk.cashier.user, D("0.00")),
        v.patient,
        "bank_transfer",
        D("50.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-FEE",
        allocations=[(inv, D("50.00"))],
    )
    url = "/api/visits/queue/board"
    [row] = ok(desk.reception.api.get(url))
    assert (row["ready"], row["awaiting_confirmation"]) == (True, False)
    policy_for("consultation")
    [row] = ok(desk.reception.api.get(url))
    assert (row["ready"], row["awaiting_confirmation"]) == (False, True)
    entry = QueueEntry.objects.get(visit=v)
    error(
        desk.reception.api.post(f"/api/visits/queue/{entry.pk}/move", {"action": "call"}),
        409,
        "LINE_AWAITING_CONFIRMATION",
    )


def test_reports_point_the_confirmer_at_the_waiting_services(
    desk: SimpleNamespace, ward: SimpleNamespace
) -> None:
    today = timezone.localdate()
    period = Filters(today, today)

    def columns(report: Any, section: str) -> list[str]:
        return [c.key for c in report.section(section).columns]

    # Off: the reports and the dashboard are what they were.
    assert "waiting_services" not in columns(reports.pending_transfers(period), "transfers")
    assert "payment_state" not in columns(reports.paid_not_performed(period), "lines")
    assert "awaiting_confirmation" not in {a.key for a in reports.dashboard().alerts}
    policy_for("drug", "lab")
    pending = reports.pending_transfers(period)
    assert pending.section("transfers").rows[0]["waiting_services"] == 2
    assert pending.metric("awaiting_confirmation") == 2
    states = {
        str(r["service"]["ar"]): r["payment_state"]["en"]  # type: ignore[index]
        for r in reports.paid_not_performed(period).section("lines").rows
    }
    assert sorted(states.values()) == [
        "Paid",
        "Waiting for transfer confirmation",
        "Waiting for transfer confirmation",
    ]
    alerts = {a.key: a for a in reports.dashboard().alerts}
    assert alerts["awaiting_confirmation"].count == 2
    assert alerts["awaiting_confirmation"].report == "pending_transfers"


def test_lists_do_not_ask_the_policy_per_line(desk: SimpleNamespace, ward: SimpleNamespace) -> None:
    """Lines paid by pending transfers are common with the policy off: no query per line."""
    url = f"/api/orders/visits/{ward.visit.pk}/lines"

    def queries(kinds: list[str]) -> int:
        policy_for(*kinds)
        with CaptureQueriesContext(connection) as ctx:
            ok(desk.doctor.api.get(url))
            ok(desk.pharmacist.api.get("/api/pharmacy/queue"))
            ok(desk.nurse.api.get("/api/orders/procedures"))
            ok(desk.tech.api.get("/api/lab/worklist"))
        return sum("core_policy" in q["sql"] for q in ctx.captured_queries)

    before = queries([])
    services = [fin.priced("procedure", "10.00") for _ in range(4)]
    extra = fin.order(ward.visit, desk.doctor.user, *services)
    inv = fin.invoice(ward.visit, desk.cashier.user, extra)
    pay.record_payment(
        fin.some(pay.current_shift(desk.cashier.user)),
        ward.visit.patient,
        "bank_transfer",
        D("40.00"),
        actor=desk.cashier.user,
        bank=Bank.objects.get(code="BOK"),
        reference="FT-MORE",
        allocations=[(inv, D("40.00"))],
    )
    assert queries([]) == before


def test_integrity_check_names_a_wrong_mark(ward: SimpleNamespace) -> None:
    [good] = integrity.run(["unconfirmed_money"]).results
    assert (good.ok, good.checked) == (True, 1)
    ServiceLine.objects.filter(pk=ward.drug.pk).update(unconfirmed_money=False)
    [bad] = integrity.run(["unconfirmed_money"]).results
    assert not bad.ok
    assert f"service line {ward.drug.pk}" in bad.problems[0]
