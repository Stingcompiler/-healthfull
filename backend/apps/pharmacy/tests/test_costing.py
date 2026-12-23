"""Cost against selling price (FEATURES 8.15, ADR 0032): the item margin, the warnings at a
receipt and to managers, the cost of a batch received again, and who may see any of it."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.catalog.models import PriceList
from apps.catalog.tests import engine
from apps.core import services as core
from apps.core.models import Notification, Policy
from apps.core.permissions import effective_permissions
from apps.core.tests import builders as b
from apps.payments.tests import api_kit as kit
from apps.payments.tests import fin
from apps.payments.tests.test_permission_matrix import _required_permissions, _schema
from apps.pharmacy import costing, queries
from apps.pharmacy import services as ps
from apps.pharmacy.models import Batch, Item, StockMove
from domain.margin import PriceStatus

pytestmark = pytest.mark.django_db
D = Decimal


class Stock:
    def __init__(self, make_user: Any) -> None:
        self.pharmacist = make_user(roles=["pharmacist"])
        self.manager = make_user(roles=["manager"])
        self.store = b.store(f"CS{b.n()}")
        self.store.allows_dispense = True
        self.store.save()
        self.supplier = ps.create_supplier(
            actor=self.pharmacist, code=f"S{b.n()}", name_ar="مورد", name_en="Supplier"
        )

    def item(self, price: str | None = None, name: str = "Paracetamol") -> Item:
        found: Item = b.item(generic_name=f"{name} {b.n()}")
        if price is not None:
            fin.set_price(found.service, price)
        return found

    def draft(self, *lines: tuple[Item, int, str, str], days: int = 400) -> Any:
        """A draft receipt of ``(item, base units, cost per unit, batch number)``."""
        receipt = ps.create_receipt(supplier=self.supplier, store=self.store, actor=self.pharmacist)
        for item, qty, cost, batch_no in lines:
            ps.add_receipt_line(
                receipt,
                item=item,
                batch_no=batch_no,
                expiry_date=timezone.localdate() + timedelta(days=days),
                quantity=qty,
                unit_cost=D(cost),
                actor=self.pharmacist,
            )
        return receipt

    def receive(self, *lines: tuple[Item, int, str, str], days: int = 400) -> Any:
        return ps.post_receipt(self.draft(*lines, days=days), actor=self.pharmacist)


@pytest.fixture
def stock(make_user: Any) -> Stock:
    return Stock(make_user)


def other_list(code: str = "PAYER1") -> PriceList:
    found: PriceList = PriceList.objects.create(
        code=code, name_ar="قائمة تعاقد", name_en="Contract", kind="payer"
    )
    return found


# --- what an item costs ----------------------------------------------------------------------


def test_the_price_is_judged_by_the_dearer_of_the_last_purchase_and_the_shelf(
    stock: Stock,
) -> None:
    item = stock.item("12.00")
    stock.receive((item, 10, "15.0000", "OLD"))
    stock.receive((item, 10, "9.0000", "NEW"))
    cost = costing.item_costs([item.pk])[item.pk]
    assert (cost.latest, cost.highest_on_hand, cost.reference) == (D(9), D(15), D(15))
    assert (cost.on_hand, cost.latest_on) == (20, timezone.localdate())
    [row] = costing.item_margins([item])
    assert row.lists[0].check.status is PriceStatus.BELOW_COST
    # Once the dear batch has left the shelf, only the last purchase counts.
    b.stock_move(Batch.objects.get(item=item, batch_no="OLD"), stock.store, "-10", "adjustment")
    [row] = costing.item_margins([item])
    assert row.cost.highest_on_hand == D(9)
    assert row.lists[0].check.status is PriceStatus.OK


def test_a_pack_cost_is_compared_per_base_unit(stock: Stock) -> None:
    """A box of 30 for 600 costs 20 a tablet; the price is per tablet as well."""
    item = stock.item("25.00")
    ps.add_unit(
        item, unit_code="box", name_ar="علبة", name_en="box", factor=30, actor=stock.pharmacist
    )
    receipt = ps.create_receipt(supplier=stock.supplier, store=stock.store, actor=stock.pharmacist)
    ps.add_receipt_line(
        receipt,
        item=item,
        batch_no="B1",
        expiry_date=timezone.localdate() + timedelta(days=400),
        quantity=2,
        unit_cost=D("600"),
        unit_code="box",
        actor=stock.pharmacist,
    )
    ps.post_receipt(receipt, actor=stock.pharmacist)
    [row] = costing.item_margins([item])
    assert row.cost.reference == D("20.0000")
    assert row.lists[0].check.margin_percent == D("20.0")
    assert row.lists[0].check.markup_percent == D("25.0")


def test_bonus_and_expired_stock_never_set_the_cost(stock: Stock) -> None:
    item = stock.item("12.00")
    stock.receive((item, 10, "8.0000", "PAID"))
    stock.receive((item, 5, "0", "BONUS"))
    expired = Batch.objects.create(
        item=item,
        batch_no="EXP",
        expiry_date=timezone.localdate() - timedelta(days=1),
        unit_cost=D("50.0000"),
    )
    b.stock_move(expired, stock.store, "5")
    cost = costing.item_costs([item.pk])[item.pk]
    assert (cost.latest, cost.highest_on_hand, cost.on_hand) == (D(8), D(8), 15)


def test_no_cost_and_no_price_are_named_not_computed(stock: Stock) -> None:
    unpriced, uncosted, never = stock.item(), stock.item("5.00"), stock.item("5.00")
    fin.version()
    stock.receive((unpriced, 5, "2", "A"), (uncosted, 5, "0", "A"))
    rows = {r.item.pk: r for r in costing.item_margins([unpriced, uncosted, never])}
    assert rows[unpriced.pk].lists[0].check.status is PriceStatus.NO_PRICE
    assert rows[uncosted.pk].lists[0].check.status is PriceStatus.NO_COST
    assert rows[never.pk].lists[0].check.status is PriceStatus.NO_COST
    assert all(r.lists[0].check.margin_percent is None for r in rows.values())


def test_warnings_name_the_list_that_loses_money(stock: Stock) -> None:
    item = stock.item("20.00")
    contract = other_list()
    fin.set_price(item.service, "9.00", price_list=contract)
    retired = other_list("RETIRED")
    fin.set_price(item.service, "1.00", price_list=retired)
    PriceList.objects.filter(pk=retired.pk).update(active=False)
    stock.receive((item, 10, "10.0000", "A"))
    [row] = costing.item_margins([item])
    assert [pl.code for pl in row.losing_lists] == ["PAYER1"]
    assert costing.items_below_cost() == 1


# --- suggested prices ------------------------------------------------------------------------


def test_nothing_is_suggested_until_the_center_sets_a_target(stock: Stock) -> None:
    item = stock.item("9.00")
    stock.receive((item, 10, "10.0000", "A"))
    [row] = costing.item_margins([item])
    assert row.lists[0].suggested is None
    core.update_policy(stock.manager, target_markup_percent=D("25"), suggested_price_step=D("5.00"))
    [row] = costing.item_margins([item])
    assert row.lists[0].suggested == D("15.00")  # 12.50 rounded up to the 5
    fin.set_price(item.service, "12.00")
    [row] = costing.item_margins([item])
    assert row.lists[0].check.status is PriceStatus.BELOW_TARGET
    fin.set_price(item.service, "30.00")  # better than the target: never suggested downwards
    [row] = costing.item_margins([item])
    assert (row.lists[0].check.status, row.lists[0].suggested) == (PriceStatus.OK, None)


# --- goods receipts --------------------------------------------------------------------------


def test_a_receipt_above_the_price_warns_and_still_posts(stock: Stock) -> None:
    losing, fine = stock.item("10.00"), stock.item("50.00")
    draft = stock.draft((losing, 10, "12.0000", "A"), (fine, 10, "12.0000", "A"))
    [warning] = queries.receipt_price_warnings(draft.pk)  # shown before posting
    assert (warning["item_id"], warning["unit_cost"], warning["price"]) == (
        losing.pk,
        "12.0000",
        "10.00",
    )
    assert warning["price_list"]["code"] == fin.cash_list().code
    posted = ps.post_receipt(draft, actor=stock.pharmacist)
    assert posted.status == "posted"
    note = Notification.objects.get(user=stock.manager, kind="prices_below_cost")
    assert note.payload["receipt_number"] == posted.number
    assert note.payload["count"] == 1
    assert "12" not in {str(v) for v in note.payload.values()}  # no cost in the message
    # The sale goes on at the price of the list.
    line = engine.settled_line(losing.service, 2, stock.pharmacist, unit_price="10.00")
    ps.dispense(
        visit=line.visit,
        store=stock.store,
        actor=stock.pharmacist,
        requests=[ps.DispenseRequest(service_line_id=line.pk, quantity=2)],
    )


def test_a_profitable_receipt_tells_nobody(stock: Stock) -> None:
    stock.receive((stock.item("50.00"), 10, "12.0000", "A"), (stock.item(), 5, "3", "B"))
    assert not Notification.objects.filter(kind="prices_below_cost").exists()


def test_a_batch_received_again_averages_its_cost_and_keeps_its_value(stock: Stock) -> None:
    item = stock.item("50.00")
    stock.receive((item, 10, "10.0000", "SAME"))
    stock.receive((item, 30, "14.0000", "SAME"))
    batch = Batch.objects.get(item=item)
    assert batch.unit_cost == D("13.0000")
    moves = StockMove.objects.filter(batch=batch).order_by("pk")
    assert [m.unit_cost for m in moves] == [D(10), D(14)]  # history keeps what was paid
    assert sum(m.qty_base * m.unit_cost for m in moves) == 40 * batch.unit_cost
    stock.receive((item, 10, "0", "SAME"))  # bonus units
    batch.refresh_from_db()
    assert batch.unit_cost == D("13.0000")
    # Twice in one receipt, in a new batch.
    stock.receive((item, 10, "10.0000", "TWICE"), (item, 10, "20.0000", "TWICE"))
    assert Batch.objects.get(item=item, batch_no="TWICE").unit_cost == D("15.0000")


# --- the endpoints ---------------------------------------------------------------------------


def test_margin_list_filters_counts_and_pages(stock: Stock, make_user: Any) -> None:
    api = kit.actor(make_user, "acc", "accountant").api
    losing, fine, uncosted = (stock.item(p) for p in ("8.00", "20.00", "20.00"))
    fin.set_price(fine.service, "5.00", price_list=other_list())
    stock.receive((losing, 5, "10", "A"), (fine, 5, "10", "A"), (uncosted, 5, "0", "A"))
    body = kit.ok(api.get("/api/pharmacy/margins"))
    assert body["price_list"]["code"] == fin.cash_list().code
    assert [pl["code"] for pl in body["price_lists"]] == [fin.cash_list().code, "PAYER1"]
    assert [i["item_id"] for i in body["items"]] == [losing.pk, uncosted.pk, fine.pk]
    assert body["counts"]["below_cost"] == 1
    assert (body["target_markup_percent"], body["suggested_price_step"]) == (None, "1.00")
    row = body["items"][0]
    assert (row["cost"], row["price"], row["status"]) == ("10.0000", "8.00", "below_cost")
    assert (row["margin_percent"], row["markup_percent"]) == ("-25.0", "-20.0")
    assert body["items"][1]["margin_percent"] is None
    assert [pl["code"] for pl in body["items"][2]["below_cost_lists"]] == ["PAYER1"]

    only = kit.ok(api.get("/api/pharmacy/margins?status=below_cost&page_size=1"))
    assert (only["count"], only["counts"]["ok"]) == (1, 1)
    contract = body["price_lists"][1]["id"]
    named = kit.ok(api.get(f"/api/pharmacy/margins?price_list_id={contract}&q=Paracetamol"))
    assert {i["item_id"]: i["status"] for i in named["items"]} == {
        fine.pk: "below_cost",
        losing.pk: "no_price",
        uncosted.pk: "no_price",
    }
    assert api.get("/api/pharmacy/margins?price_list_id=999999").status_code == 404
    one = kit.ok(api.get(f"/api/pharmacy/items/{fine.pk}/margin"))
    assert [(r["price_list"]["code"], r["status"]) for r in one["lists"]] == [
        (fin.cash_list().code, "ok"),
        ("PAYER1", "below_cost"),
    ]


def test_a_center_without_prices_gets_an_empty_list(stock: Stock, make_user: Any) -> None:
    from apps.catalog.models import PriceItem, PriceListVersion

    stock.item()
    PriceItem.objects.all().delete()
    PriceListVersion.objects.all().delete()
    body = kit.ok(kit.actor(make_user, "acc", "accountant").api.get("/api/pharmacy/margins"))
    assert (body["items"], body["price_list"], body["price_lists"]) == ([], None, [])


def test_the_query_count_does_not_grow_with_items_or_lists(stock: Stock) -> None:
    Policy.load()

    def count() -> int:
        with CaptureQueriesContext(connection) as ctx:
            queries.margins(price_list_id=None, status=None, q=None, page=1, page_size=100)
        return len(ctx.captured_queries)

    stock.receive((stock.item("8.00"), 5, "10", "A"))
    once = count()
    for i in range(4):
        item = stock.item("8.00")
        fin.set_price(item.service, "5.00", price_list=other_list(f"L{i}"))
        stock.receive((item, 5, "10", "A"))
    assert count() == once


# --- who may see a cost ----------------------------------------------------------------------

COST_READS = (
    "/api/pharmacy/margins",
    "/api/pharmacy/items/{item}/margin",
    "/api/pharmacy/receipts/{receipt}/price-warnings",
)
#: Property names that carry a cost or a figure it can be worked out from.
_COST_WORDS = ("cost", "margin", "markup")
#: The doctor's order estimate is a selling price, and these name no cost of stock.
_NOT_A_COST = {"show_estimated_cost", "estimated_cost", "below_cost", "no_cost"}


@pytest.mark.parametrize(
    "role",
    ["doctor", "cashier", "cashier_supervisor", "receptionist", "nurse", "lab_tech", "display"],
)
def test_cost_is_refused_to_everyone_who_does_not_keep_stock(
    stock: Stock, make_user: Any, role: str
) -> None:
    item = stock.item("8.00")
    receipt = stock.receive((item, 5, "10", "A"))
    api = kit.actor(make_user, f"no_{role}", role).api
    for path in COST_READS:
        response = api.get(path.format(item=item.pk, receipt=receipt.pk))
        assert response.status_code == 403, (role, path)


def test_the_price_permission_is_needed_too(stock: Stock, make_user: Any) -> None:
    from apps.core.models import Role, RolePermission

    item = stock.item("8.00")
    receipt = stock.receive((item, 5, "10", "A"))
    RolePermission.objects.update_or_create(
        role=Role.objects.get(code="pharmacist"),
        code="catalog.view_prices",
        defaults={"allowed": False},
    )
    api = kit.actor(make_user, "ph_noprice", "pharmacist").api
    for path in COST_READS:
        response = api.get(path.format(item=item.pk, receipt=receipt.pk))
        assert response.json()["details"]["permission"] == "catalog.view_prices"


def _cost_fields(schema: Any, node: Any, seen: set[str]) -> set[str]:
    """Every property name with a cost in it, reachable from a response schema."""
    found: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref not in seen:
            seen.add(ref)
            found |= _cost_fields(schema, schema["components"]["schemas"][ref.split("/")[-1]], seen)
        for key, value in (node.get("properties") or {}).items():
            if key not in _NOT_A_COST and any(w in key for w in _COST_WORDS):
                found.add(key)
            found |= _cost_fields(schema, value, seen)
        for key, value in node.items():
            if key != "properties":
                found |= _cost_fields(schema, value, seen)
    elif isinstance(node, list):
        for value in node:
            found |= _cost_fields(schema, value, seen)
    return found


def test_no_response_a_doctor_cashier_or_patient_reads_can_carry_a_cost(make_user: Any) -> None:
    """Over the whole OpenAPI schema: an operation whose answer has a cost field needs a code
    that none of these roles holds. A cost added to a shared schema fails here."""
    schema = _schema()
    required = _required_permissions()
    roles = ("doctor", "cashier", "cashier_supervisor", "receptionist", "nurse", "lab_tech")
    held = {r: effective_permissions(make_user(roles=[r])) for r in roles}
    carrying = {}
    for item in schema["paths"].values():
        for op in item.values():
            answers = [v for k, v in op["responses"].items() if str(k).startswith("2")]
            fields = _cost_fields(schema, answers, set())
            if fields:
                carrying[op["operationId"]] = fields
    assert "pharmacy_list_margins" in carrying  # the sweep does find them
    assert "pharmacy_get_receipt" in carrying
    for operation, fields in carrying.items():
        code = required.get(operation)
        assert code, (operation, fields)  # never open, never the patient portal
        for role in roles:
            assert code not in held[role], (operation, role, fields)
