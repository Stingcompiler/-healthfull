"""Batches on hold (ADR 0037): owned, counted, never given.

Every way stock leaves the pharmacy is tried against a held batch, through the services and by
writing the move directly, and a hold is raced against a dispense in both orders.
"""

from __future__ import annotations

import threading
from decimal import Decimal
from functools import partial

import pytest
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.core.models import Notification, Policy
from apps.core.tests import builders as b
from apps.payables.tests.scene import Books, books_agree
from apps.pharmacy import costing, holds
from apps.pharmacy import hold_queries as hq
from apps.pharmacy import queries as pq
from apps.pharmacy import services as ps
from apps.pharmacy.models import (
    Batch,
    BatchHold,
    BatchHoldRelease,
    Dispense,
    StockBalance,
    StockMove,
    Store,
)
from apps.pharmacy.tests.test_services import TODAY, balance, expiry, paid_line, req, stock
from domain.errors import DomainError
from domain.stock import Pick

pytestmark = pytest.mark.django_db


@pytest.fixture
def pharmacist(make_user):
    return make_user(roles=["pharmacist"])


@pytest.fixture
def colleague(make_user):
    return make_user(roles=["pharmacist"])


@pytest.fixture
def manager(make_user):
    return make_user(roles=["manager"])


@pytest.fixture
def store():
    st = b.store("PHARM")
    st.allows_dispense = True
    st.save()
    return st


@pytest.fixture
def item():
    return b.item(generic_name="Insulin glargine", storage="fridge")


@pytest.fixture
def near(item, store) -> Batch:
    """The batch FEFO would give first."""
    return stock(item, store, 10, expiry(30), "NEAR")


@pytest.fixture
def far(item, store) -> Batch:
    return stock(item, store, 10, expiry(300), "FAR")


def quarantine() -> Store:
    st = b.store("QUAR")
    st.kind = "quarantine"
    st.save()
    return st


def hold(batch, actor, store=None, reason="RECALLED", note="") -> BatchHold:
    return holds.place_hold(batch=batch, store=store, actor=actor, reason_code=reason, note=note)


def release(h, actor, reason="CHECKED", note="the supplier wrote back") -> BatchHoldRelease:
    return holds.release_hold(h, actor=actor, reason_code=reason, note=note)


def refused(call) -> DomainError:
    with pytest.raises(DomainError) as exc:
        call()
    return exc.value


def give(line, store, actor, qty=4, **kw) -> Dispense:
    return ps.dispense(
        visit=line.visit, store=store, actor=actor, requests=[req(line, qty, **kw)], today=TODAY
    )


# --- giving ------------------------------------------------------------


@pytest.mark.parametrize("everywhere", [True, False])
def test_the_next_good_batch_is_suggested_and_given(
    everywhere, item, store, near, far, pharmacist
) -> None:
    assert ps.suggest_batches(item, store, 4) == (Pick(near.pk, 4),)
    hold(near, pharmacist, None if everywhere else store)
    assert ps.suggest_batches(item, store, 4) == (Pick(far.pk, 4),)
    line = paid_line(b.visit(), item, 4)
    given = give(line, store, pharmacist)
    # No override and no reason: the pharmacist only took what was suggested.
    (row,) = given.lines.all()
    assert (row.batch_id, row.batch_override) == (far.pk, False)
    assert (balance(near, store), balance(far, store)) == (10, 6)


def test_a_held_batch_is_not_given_with_an_override_reason_either(
    item, store, near, far, pharmacist
) -> None:
    hold(near, pharmacist)
    line = paid_line(b.visit(), item, 4)
    err = refused(
        lambda: give(
            line,
            store,
            pharmacist,
            batches=[ps.BatchPick(near.pk, 4)],
            override_reason_code="OTHER",
            override_note="the patient insists",
        )
    )
    assert err.code == "BATCH_ON_HOLD"
    assert err.details["batch_id"] == near.pk
    assert not Dispense.objects.exists()


def test_a_prescription_says_the_stock_is_held_not_that_it_ran_out(
    item, store, near, pharmacist
) -> None:
    hold(near, pharmacist, reason="LOOKS_WRONG", note="cloudy")
    line = paid_line(b.visit(), item, 4)
    err = refused(lambda: give(line, store, pharmacist))
    assert (err.code, err.details["held"], err.details["available"]) == ("BATCH_ON_HOLD", 10, 0)
    (shown,) = pq.dispense_visit(line.visit_id, store_id=store.pk)["lines"]
    assert (shown["fefo"], shown["available"], shown["held"]) == (None, 0, 10)
    (row,) = shown["batches"]
    assert row["hold"]["reason"]["code"] == "LOOKS_WRONG"
    assert row["hold"]["note"] == "cloudy"
    assert row["hold"]["placed_by"]["id"] == pharmacist.pk
    # More than the held units could have covered: this really is a shortage.
    big = paid_line(b.visit(), item, 40)
    assert refused(lambda: give(big, store, pharmacist, 40)).code == "STOCK_INSUFFICIENT"


def test_a_box_already_in_hand_is_not_silently_swapped(item, store, near, far, pharmacist) -> None:
    line = paid_line(b.visit(), item, 4)
    (shown,) = pq.dispense_visit(line.visit_id, store_id=store.pk)["lines"]
    boxes = [p["batch_id"] for p in shown["fefo"]]
    hold(near, pharmacist)
    # The screen still showed NEAR: recording FAR would hide that NEAR was handed over.
    err = refused(lambda: give(line, store, pharmacist, shown_batches=boxes))
    assert (err.code, err.details["batch_id"]) == ("BATCH_ON_HOLD", near.pk)
    give(line, store, pharmacist, shown_batches=[far.pk])
    assert balance(near, store) == 10


def test_a_hold_of_one_store_leaves_the_other_store_free(item, store, near, pharmacist) -> None:
    other = b.store("OTHER")
    b.stock_move(near, other, "5")
    hold(near, pharmacist, other)
    assert ps.suggest_batches(item, store, 4) == (Pick(near.pk, 4),)
    assert refused(lambda: ps.suggest_batches(item, other, 4)).code == "BATCH_ON_HOLD"


def test_a_later_delivery_of_a_recalled_batch_is_held_too(item, store, near, pharmacist) -> None:
    line = paid_line(b.visit(), item, 10)
    give(line, store, pharmacist, 10)
    hold(near, pharmacist)  # nothing left, but the patients are looked for
    receipt = ps.create_receipt(
        store=store, supplier=b_supplier(), actor=pharmacist, supplier_invoice_no="1"
    )
    ps.add_receipt_line(
        receipt,
        item=item,
        batch_no="NEAR",
        expiry_date=near.expiry_date,
        quantity=5,
        unit_code=None,
        unit_cost=Decimal("2.5"),
        actor=pharmacist,
    )
    ps.post_receipt(receipt, actor=pharmacist)
    assert balance(near, store) == 5
    assert refused(lambda: ps.suggest_batches(item, store, 1)).code == "BATCH_ON_HOLD"


def b_supplier():
    from apps.pharmacy.models import Supplier

    return Supplier.objects.create(code=f"S{b.n()}", name_ar="مورد", name_en="Supplier")


# --- what stays allowed ------------------------------------------------------------


def test_write_off_count_and_return_from_a_patient_stay_possible(
    item, store, near, pharmacist, manager
) -> None:
    line = paid_line(b.visit(), item, 2, billing_status="settled")
    given = give(line, store, pharmacist, 2)
    hold(near, pharmacist)
    ps.return_dispense(
        given.lines.get(),
        quantity=1,
        actor=pharmacist,
        reason_code="OTHER",
        note="brought back after the call",
        approver=manager,
    )
    assert balance(near, store) == 9
    adjustment = ps.request_adjustment(
        store=store,
        lines=[(near.pk, -4, "")],
        reason_code="OTHER",
        actor=pharmacist,
        note="spoiled",
    )
    ps.approve_adjustment(adjustment, actor=manager)
    count = ps.start_count(store, actor=pharmacist, items=[item])
    ps.record_count(count, batch=near, counted_qty=3, actor=pharmacist)
    ps.post_count(count, actor=manager)
    assert balance(near, store) == 3
    assert refused(lambda: ps.suggest_batches(item, store, 1)).code == "BATCH_ON_HOLD"


# --- moving between stores ------------------------------------------------------------


def moved(batch, frm, to, qty, actor):
    return ps.create_transfer(from_store=frm, to_store=to, lines=[(batch.pk, qty)], actor=actor)


def test_a_held_batch_moves_to_quarantine_and_stays_held_there(
    item, store, near, pharmacist, manager
) -> None:
    ward, quar = b.store("WARD"), quarantine()
    early = moved(near, store, ward, 3, pharmacist)  # drafted before the hold
    first = hold(near, pharmacist, store, "TEMPERATURE")
    assert refused(lambda: moved(near, store, ward, 1, pharmacist)).code == "BATCH_ON_HOLD"
    assert refused(lambda: ps.send_transfer(early, actor=pharmacist)).code == "BATCH_ON_HOLD"
    assert balance(near, store) == 10

    trip = ps.send_transfer(moved(near, store, quar, 10, pharmacist), actor=pharmacist)
    ps.receive_transfer(trip, actor=manager)
    assert (balance(near, store), balance(near, quar)) == (0, 10)
    follower = BatchHold.objects.get(store=quar)
    # It is the pharmacist's hold still, so the manager who carried the box may release it.
    assert (follower.follows_id, follower.placed_by_id) == (first.pk, pharmacist.pk)
    assert follower.reason_code_id == first.reason_code_id
    assert refused(lambda: moved(near, quar, store, 1, pharmacist)).code == "BATCH_ON_HOLD"
    assert refused(lambda: release(follower, pharmacist)).code == "HOLD_RELEASE_SELF"
    release(follower, manager)
    back = ps.send_transfer(moved(near, quar, store, 10, pharmacist), actor=pharmacist)
    ps.receive_transfer(back, actor=pharmacist)
    assert balance(near, store) == 10


def test_a_held_batch_goes_back_to_the_main_store_to_be_returned(
    item, store, near, pharmacist, manager
) -> None:
    """Goods go back to a supplier from the store that received them (ADR 0036), often the
    main store, while the box in doubt stands in the pharmacy."""
    main, ward, quar = b.store("MST"), b.store("WARD"), quarantine()
    Store.objects.filter(pk=main.pk).update(kind="main")
    Store.objects.filter(pk=ward.pk).update(kind="ward")
    main.refresh_from_db()
    ward.refresh_from_db()
    hold(near, pharmacist, store)
    for frm, to, qty in ((store, quar, 10), (quar, main, 10)):
        trip = ps.send_transfer(moved(near, frm, to, qty, pharmacist), actor=pharmacist)
        ps.receive_transfer(trip, actor=pharmacist)
        assert holds.held_stock([near.pk]).covers(near.pk, to.pk)
    assert balance(near, main) == 10
    assert refused(lambda: moved(near, main, ward, 1, pharmacist)).code == "BATCH_ON_HOLD"

    # A main store that serves patients is a store like any other.
    Store.objects.filter(pk=main.pk).update(allows_dispense=True)
    main.refresh_from_db()
    back = stock(item, store, 5, expiry(40), "THIRD")
    hold(back, pharmacist)
    assert refused(lambda: moved(back, store, main, 1, pharmacist)).code == "BATCH_ON_HOLD"
    b.db_rejects(partial(b.stock_move, back, store, "-1", kind="transfer_out"), "BATCH_ON_HOLD")


@pytest.mark.parametrize("everywhere", [True, False])
def test_a_held_batch_is_returned_to_its_supplier_and_lowers_the_debt(everywhere) -> None:
    """The path of ADR 0036, from the pharmacy shelf to the receiving store to the supplier."""
    c = Books()
    Store.objects.filter(pk=c.store.pk).update(kind="main")
    c.store.refresh_from_db()
    shelf = b.store("SHELF")
    receipt = c.receive("50.00")
    batch = receipt.lines.get().batch
    assert batch is not None
    trip = ps.send_transfer(moved(batch, c.store, shelf, 4, c.pharmacist), actor=c.pharmacist)
    ps.receive_transfer(trip, actor=c.pharmacist)

    placed = hold(batch, c.pharmacist, None if everywhere else shelf)
    back = ps.send_transfer(moved(batch, shelf, c.store, 4, c.pharmacist), actor=c.pharmacist)
    ps.receive_transfer(back, actor=c.pharmacist)
    assert holds.held_stock([batch.pk]).covers(batch.pk, c.store.pk)

    c.send_back(receipt, 10)
    assert (balance(batch, c.store), balance(batch, shelf)) == (0, 0)
    assert c.debt(receipt).open_amount == 0
    books_agree()
    # Sending it back does not release it: the next box of that batch is held too.
    assert not BatchHoldRelease.objects.filter(hold=placed).exists()


def test_a_hold_placed_while_the_box_is_on_its_way_arrives_with_it(
    item, store, near, pharmacist
) -> None:
    ward = b.store("WARD")
    trip = ps.send_transfer(moved(near, store, ward, 4, pharmacist), actor=pharmacist)
    first = hold(near, pharmacist, store, "TEMPERATURE")
    hold(near, pharmacist, store, "LOOKS_WRONG")
    ps.receive_transfer(trip, actor=pharmacist)
    assert BatchHold.objects.filter(store=ward).count() == 2
    assert holds.held_stock([near.pk]).covers(near.pk, ward.pk)
    # A second box of the same hold does not double it.
    b.stock_move(near, ward, "1")
    assert (
        holds.carry_holds([near.pk], from_store_id=store.pk, to_store_id=ward.pk, at=timezone.now())
        == []
    )
    assert first.followers.count() == 1


def test_cancelling_a_transfer_brings_held_units_back(item, store, near, pharmacist) -> None:
    ward = b.store("WARD")
    trip = ps.send_transfer(moved(near, store, ward, 4, pharmacist), actor=pharmacist)
    hold(near, pharmacist)
    ps.cancel_transfer(trip, actor=pharmacist, note="recalled")
    assert balance(near, store) == 10


# --- placing and releasing ------------------------------------------------------------


def test_who_may_hold_and_release(item, store, near, pharmacist, manager, make_user) -> None:
    cashier = make_user(roles=["cashier"])
    with pytest.raises(PermissionDenied):
        hold(near, cashier)
    first = hold(near, pharmacist, note="  the authority's letter  ")
    assert (first.placed_by, first.note) == (pharmacist, "the authority's letter")
    assert abs((timezone.now() - first.placed_at).total_seconds()) < 60
    with pytest.raises(PermissionDenied):
        release(first, cashier)
    # Whoever dispenses is told, in one message.
    assert Notification.objects.filter(kind="batch_held", user=pharmacist).count() == 1

    same = refused(lambda: hold(near, manager))
    assert (same.code, same.details["hold_id"]) == ("BATCH_ALREADY_HELD", first.pk)
    second = hold(near, manager, reason="SUSPECT_SOURCE")
    assert hq.hold_detail(first.pk, reader=manager)["other_holds"] == 1
    release(first, manager)
    # Still held for the other reason.
    assert refused(lambda: ps.suggest_batches(item, store, 1)).code == "BATCH_ON_HOLD"
    done = release(second, pharmacist)
    assert (done.released_by, done.note) == (pharmacist, "the supplier wrote back")
    assert ps.suggest_batches(item, store, 1) == (Pick(near.pk, 1),)
    assert refused(lambda: release(second, pharmacist)).code == "HOLD_ALREADY_RELEASED"


def test_reasons_are_required(near, pharmacist, manager) -> None:
    assert refused(lambda: hold(near, pharmacist, reason=None)).code == "REASON_REQUIRED"
    assert refused(lambda: hold(near, pharmacist, reason="OTHER")).code == "REASON_NOTE_REQUIRED"
    assert refused(lambda: hold(near, pharmacist, reason="CHECKED")).code == "REASON_UNKNOWN"
    h = hold(near, pharmacist)
    assert refused(lambda: release(h, manager, reason="")).code == "REASON_REQUIRED"
    assert refused(lambda: release(h, manager, note=" ")).code == "REASON_NOTE_REQUIRED"
    assert not BatchHoldRelease.objects.exists()


def test_one_person_releases_only_where_the_center_said_so(near, pharmacist, manager) -> None:
    h = hold(near, pharmacist)
    assert refused(lambda: release(h, pharmacist)).code == "HOLD_RELEASE_SELF"
    b.db_rejects(lambda: direct_release(h, pharmacist), match="HOLD_RELEASE_SELF")
    Policy.load()
    Policy.objects.update(hold_release_second_person=False)
    assert release(h, pharmacist).released_by == pharmacist


def direct_release(h, user):
    from apps.core.models import ReasonCode

    return BatchHoldRelease.objects.create(
        hold=h,
        reason_code=ReasonCode.objects.get(category="batch_release", code="CHECKED"),
        note="x",
        released_by=user,
        released_at=timezone.now(),
    )


# --- the database ------------------------------------------------------------


def test_the_database_refuses_what_skips_the_services(
    item, store, near, far, pharmacist, manager
) -> None:
    ward, quar = b.store("WARD"), quarantine()
    h = hold(near, pharmacist, store)
    for kind in ("dispense", "transfer_out"):
        b.db_rejects(partial(b.stock_move, near, store, "-1", kind=kind), match="BATCH_ON_HOLD")
        b.stock_move(far, store, "-1", kind=kind)
    for kind in ("adjustment", "count_correction"):
        b.stock_move(near, store, "-1", kind=kind)
    b.stock_move(near, store, "1", kind="return")

    # Out to quarantine passes; the same document may not be claimed for another store.
    trip = ps.send_transfer(moved(near, store, quar, 2, pharmacist), actor=pharmacist)
    b.db_rejects(
        lambda: StockMove.objects.create(
            item=item,
            batch=near,
            store=quar,
            qty_base=2,
            kind="transfer_in",
            source_type="transfer",
            source_id=trip.pk,
            unit_cost=1,
        ),
        match="BATCH_ON_HOLD",
    )
    # A hold and its release are for good.
    b.db_rejects(
        lambda: BatchHold.objects.filter(pk=h.pk).update(note="nothing"), match="pgtrigger"
    )
    b.db_rejects(lambda: BatchHold.objects.filter(pk=h.pk).delete(), match="pgtrigger")
    r = release(h, manager)
    b.db_rejects(lambda: BatchHoldRelease.objects.filter(pk=r.pk).delete(), match="pgtrigger")
    b.stock_move(near, store, "-1", kind="dispense")
    # A follower names the first hold of the same batch, in the name of who placed it.
    for wrong in ({"batch": far}, {"placed_by": manager}):
        values = {
            "batch": near,
            "store": ward,
            "reason_code": h.reason_code,
            "placed_by": pharmacist,
            "placed_at": timezone.now(),
            "follows": h,
        }
        b.db_rejects(partial(BatchHold.objects.create, **{**values, **wrong}), match="HOLD_INVALID")


def test_a_quarantine_store_never_dispenses(store) -> None:
    b.db_rejects(
        lambda: Store.objects.filter(pk=store.pk).update(kind="quarantine"),
        match="quarantine_never_dispenses",
    )


# --- figures ------------------------------------------------------------


def test_held_stock_is_owned_but_not_available(item, store, near, far, pharmacist) -> None:
    item.min_stock, item.reorder_qty = Decimal(10), Decimal(0)
    item.save()
    Batch.objects.filter(pk=near.pk).update(unit_cost=Decimal("9.0000"))
    assert ps.low_stock() == []
    assert costing.item_costs([item.pk])[item.pk].highest_on_hand == Decimal("9.0000")
    hold(near, pharmacist)
    (low,) = ps.low_stock()
    # Ten of the twenty may be given: at the minimum, and ten more reach twice of it.
    assert (low.on_hand, low.held, low.suggested_order) == (20, 10, 10)
    assert ps.low_stock(store=store)[0].held == 10
    assert ps.on_hand(item) == 20
    row = pq.item_detail(item.pk)
    assert (row["on_hand"], row["held"], row["low"]) == (20, 10, True)
    assert [x["hold"] is not None for x in row["batches"]] == [True, False]
    # Its price is judged by what can be sold; the last purchase cost stands.
    cost = costing.item_costs([item.pk])[item.pk]
    assert (cost.on_hand, cost.highest_on_hand) == (10, Decimal("2.5000"))
    # It is still listed before it expires, marked, and a sale does not offer it.
    (exp,) = pq.expiry(days=60, store_id=None)
    assert (exp["on_hand"], exp["hold"]["reason"]["code"]) == (10, "RECALLED")
    (sale,) = [s for s in pq.sale_services(None) if s["item_id"] == item.pk]
    assert (sale["on_hand"], sale["held"]) == (10, 10)


def test_dispensing_beside_a_hold_warns_at_the_available_minimum(
    item, store, near, far, pharmacist
) -> None:
    item.min_stock = Decimal(6)
    item.save()
    hold(near, pharmacist)
    line = paid_line(b.visit(), item, 4)
    give(line, store, pharmacist)  # 6 of FAR left, 10 of NEAR on hold
    (note,) = Notification.objects.filter(kind="stock_low", user=pharmacist)
    assert note.payload["on_hand"] == 6


# --- the recall list ------------------------------------------------------------


def test_the_recall_list_names_each_patient_once(
    item, store, near, far, pharmacist, manager
) -> None:
    from apps.patients import services as patients

    visit, other = b.visit(), b.visit()
    first = give(paid_line(visit, item, 2), store, pharmacist, 2)
    give(paid_line(visit, item, 1), store, pharmacist, 1)
    give(paid_line(other, item, 7), store, pharmacist, 7)
    give(paid_line(b.visit(), item, 3), store, pharmacist, 3)  # FAR: not on the list
    ps.return_dispense(
        first.lines.get(),
        quantity=2,
        actor=pharmacist,
        reason_code="OTHER",
        note="unopened",
        approver=manager,
    )
    h = hold(near, pharmacist)
    out = hq.recipients(h.pk)
    assert out["store"] is None
    assert [r["patient"]["id"] for r in out["recipients"]] == [other.patient_id, visit.patient_id]
    mine = out["recipients"][1]
    assert (mine["given"], mine["returned"], len(mine["dispenses"])) == (3, 2, 2)

    # A file merged since is reached under the one that is still used.
    patients.merge_patients(
        source=visit.patient, target=other.patient, actor=manager, reason_note="same person"
    )
    (only,) = hq.recipients(h.pk)["recipients"]
    assert (only["patient"]["id"], only["given"]) == (other.patient_id, 10)
    # It stays readable after the release: the calls may not be finished.
    release(h, manager)
    assert len(hq.recipients(h.pk)["recipients"]) == 1


def test_the_recall_list_of_one_store_is_what_it_gave(item, store, near, pharmacist) -> None:
    annex = b.store("ANNEX")
    annex.allows_dispense = True
    annex.save()
    b.stock_move(near, annex, "5")
    here, there = b.visit(), b.visit()
    give(paid_line(here, item, 1), store, pharmacist, 1)
    give(paid_line(there, item, 1), annex, pharmacist, 1)

    def patients_of(h):
        return {r["patient"]["id"] for r in hq.recipients(h.pk)["recipients"]}

    assert patients_of(hold(near, pharmacist, annex)) == {there.patient_id}
    assert patients_of(hold(near, pharmacist)) == {here.patient_id, there.patient_id}


def test_batches_are_found_also_when_none_is_left(item, store, near, far, pharmacist) -> None:
    give(paid_line(b.visit(), item, 10), store, pharmacist, 10)
    hold(far, pharmacist)
    rows = hq.search_batches("glargine")
    assert [(r["batch_no"], r["on_hand"], r["held"]) for r in rows] == [
        ("FAR", 10, True),
        ("NEAR", 0, False),
    ]
    assert [r["batch_no"] for r in hq.search_batches("near")] == ["NEAR"]
    assert hq.search_batches("  ") == []


# --- racing ------------------------------------------------------------


class Racer(threading.Thread):
    """Runs ``work`` in its own connection and keeps how it ended."""

    def __init__(self, work) -> None:
        super().__init__()
        self.work, self.outcome = work, ""

    def run(self) -> None:
        try:
            self.work()
            self.outcome = "ok"
        except DomainError as exc:
            self.outcome = exc.code
        except DatabaseError as exc:
            self.outcome = str(exc).split(":")[0]
        finally:
            connection.close()


def race(first, second) -> tuple[bool, str]:
    """``second`` starts while ``first`` is done but not committed. Returns whether it had to
    wait, and how it ended."""
    with transaction.atomic():
        first()
        racer = Racer(second)
        racer.start()
        racer.join(timeout=1.5)
        waited = racer.is_alive()
    racer.join(timeout=30)
    assert not racer.is_alive()
    return waited, racer.outcome


@pytest.fixture
def scene(make_user):
    st = b.store("RACE")
    st.allows_dispense = True
    st.save()
    it = b.item()
    batch = stock(it, st, 10, expiry(90))
    return {
        "store": st,
        "batch": batch,
        "user": make_user(roles=["pharmacist"]),
        "line": paid_line(b.visit(), it, 4),
    }


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("everywhere", [True, False])
def test_a_dispense_that_meets_a_hold_being_placed_is_refused(scene, everywhere) -> None:
    where = None if everywhere else scene["store"]
    waited, outcome = race(
        lambda: hold(scene["batch"], scene["user"], where),
        lambda: give(scene["line"], scene["store"], scene["user"]),
    )
    assert (waited, outcome) == (True, "BATCH_ON_HOLD")
    assert StockBalance.objects.get(batch=scene["batch"]).qty_base == 10


@pytest.mark.django_db(transaction=True)
def test_a_hold_that_meets_a_dispense_waits_and_knows_the_patient(scene) -> None:
    waited, outcome = race(
        lambda: give(scene["line"], scene["store"], scene["user"]),
        lambda: hold(scene["batch"], scene["user"]),
    )
    assert (waited, outcome) == (True, "ok")
    placed = BatchHold.objects.get()
    (who,) = hq.recipients(placed.pk)["recipients"]
    assert (who["patient"]["id"], who["given"]) == (scene["line"].visit.patient_id, 4)
    assert who["last_given_at"] <= placed.placed_at


@pytest.mark.django_db(transaction=True)
def test_the_database_alone_orders_a_move_and_a_hold(scene) -> None:
    from apps.core.models import ReasonCode

    reason = ReasonCode.objects.get(category="batch_hold", code="RECALLED")

    def bare_hold():
        BatchHold.objects.create(
            batch=scene["batch"],
            reason_code=reason,
            placed_by=scene["user"],
            placed_at=timezone.now(),
        )

    def bare_move():
        b.stock_move(scene["batch"], scene["store"], "-1", kind="dispense")

    assert race(bare_move, bare_hold) == (True, "ok")
    release(BatchHold.objects.get(), make_other(scene["user"]))
    assert race(bare_hold, bare_move) == (True, "BATCH_ON_HOLD")


def make_other(user):
    from apps.core.models import Role, User

    other = User.objects.create_user(username=f"other{b.n()}", password="x-Pass-12345")
    other.roles.add(Role.objects.get(code="manager"))
    assert other.pk != user.pk
    return other


@pytest.mark.django_db(transaction=True)
def test_many_dispenses_and_a_hold_neither_deadlock_nor_leak(scene, make_user) -> None:
    lines = [paid_line(b.visit(), scene["batch"].item, 1) for _ in range(5)]
    racers = [Racer(lambda ln=ln: give(ln, scene["store"], scene["user"], 1)) for ln in lines] + [
        Racer(lambda: hold(scene["batch"], scene["user"]))
    ]
    for r in racers:
        r.start()
    for r in racers:
        r.join(timeout=60)
    outcomes = [r.outcome for r in racers]
    assert outcomes[-1] == "ok", outcomes
    assert set(outcomes[:-1]) <= {"ok", "BATCH_ON_HOLD"}, outcomes
    placed = BatchHold.objects.get()
    given = Dispense.objects.count()
    assert given == outcomes[:-1].count("ok")
    assert StockBalance.objects.get(batch=scene["batch"]).qty_base == 10 - given
    assert not Dispense.objects.filter(dispensed_at__gt=placed.placed_at).exists()
