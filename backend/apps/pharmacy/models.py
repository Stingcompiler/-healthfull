"""Pharmacy and inventory (ARCHITECTURE 4.8, FEATURES 8, invariant 5).

* ``StockMove`` is the append-only stock ledger in base units (signed); on-hand is the sum of
  moves. Stock decrements at dispense, never at invoicing.
* ``StockBalance`` is the per (batch, store) projection of the moves. Only the
  ``stock_balance`` trigger on ``StockMove`` writes it (direct writes are refused), and its
  ``qty_base >= 0`` check makes the move that would take stock negative fail: stock never
  goes negative, enforced by the database. Services still lock the balance rows
  (``select_for_update``) and check with ``domain/stock.py`` first, to answer
  ``STOCK_INSUFFICIENT`` cleanly.
* Documents (receipts, adjustments, counts, transfers) are editable while draft/open and
  frozen once posted, approved, received or cancelled. Dispenses are append-only.
"""

from __future__ import annotations

from typing import ClassVar

import pgtrigger
from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Q

from apps.core.db import (
    CENTER_TIME_ZONE,
    append_only,
    choice_check,
    cost_field,
    money_field,
    parent_must_be_editable,
    protect_when,
    quantity_field,
    track_history,
    truncate_guard,
)


@track_history()
class DrugClass(models.Model):
    """A drug class used for allergy alerts at prescribing (FEATURES 3.2), e.g. penicillins."""

    code = models.CharField(max_length=40, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "drug class"
        verbose_name_plural = "drug classes"
        ordering: ClassVar[list[str]] = ["code"]

    def __str__(self) -> str:
        return self.name_en or self.code


class DosageForm(models.TextChoices):
    TABLET = "tablet", "Tablet"
    CAPSULE = "capsule", "Capsule"
    SYRUP = "syrup", "Syrup"
    SUSPENSION = "suspension", "Suspension"
    INJECTION = "injection", "Injection"
    INFUSION = "infusion", "Infusion"
    CREAM = "cream", "Cream or ointment"
    DROPS = "drops", "Drops"
    INHALER = "inhaler", "Inhaler"
    SUPPOSITORY = "suppository", "Suppository"
    SACHET = "sachet", "Sachet"
    SUPPLY = "supply", "Medical supply"
    OTHER = "other", "Other"


class Storage(models.TextChoices):
    ROOM = "room", "Room temperature"
    COOL = "cool", "Cool place"
    FRIDGE = "fridge", "Refrigerated (2-8 C)"
    FROZEN = "frozen", "Frozen"


@track_history()
class Item(models.Model):
    """Stock item master (FEATURES 8.1), one per catalog service of kind drug/consumable."""

    service = models.OneToOneField(
        "catalog.Service", on_delete=models.PROTECT, related_name="stock_item"
    )
    generic_name = models.CharField(max_length=200)
    generic_name_ar = models.CharField(
        max_length=200,
        blank=True,
        help_text="Arabic generic name for the Arabic screens; empty shows the Latin one.",
    )
    brand_name = models.CharField(max_length=200, blank=True)
    form = models.CharField(max_length=20, choices=DosageForm.choices, default=DosageForm.TABLET)
    strength = models.CharField(max_length=60, blank=True)
    base_unit_code = models.CharField(max_length=20, help_text="Smallest unit, e.g. tablet, ml.")
    base_unit_name_ar = models.CharField(max_length=50)
    base_unit_name_en = models.CharField(max_length=50)
    barcode = models.CharField(max_length=60, blank=True)
    min_stock = quantity_field(default=0, help_text="Low stock alert threshold (base units).")
    reorder_qty = quantity_field(default=0, help_text="Suggested reorder quantity (base units).")
    storage = models.CharField(max_length=10, choices=Storage.choices, default=Storage.ROOM)
    is_controlled = models.BooleanField(default=False)
    drug_classes = models.ManyToManyField(DrugClass, blank=True, related_name="items")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "stock item"
        ordering: ClassVar[list[str]] = ["generic_name"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("form", DosageForm, "pharmacy_item_form_valid"),
            choice_check("storage", Storage, "pharmacy_item_storage_valid"),
            models.CheckConstraint(
                condition=Q(min_stock__gte=0) & Q(reorder_qty__gte=0),
                name="pharmacy_item_levels_non_negative",
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=~Q(barcode=""), name="pharmacy_item_barcode_unique"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            GinIndex(
                fields=["generic_name"],
                opclasses=["gin_trgm_ops"],
                name="pharmacy_item_generic_trgm",
            ),
            GinIndex(
                fields=["brand_name"], opclasses=["gin_trgm_ops"], name="pharmacy_item_brand_trgm"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.generic_name} {self.strength}".strip()


@track_history()
class UnitConversion(models.Model):
    """A pack unit of an item: 1 ``unit_code`` = ``factor`` base units (box -> strip -> tablet)."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="units")
    unit_code = models.CharField(max_length=20)
    name_ar = models.CharField(max_length=50)
    name_en = models.CharField(max_length=50)
    factor = quantity_field()
    barcode = models.CharField(max_length=60, blank=True)
    is_dispensable = models.BooleanField(default=True)
    is_purchase_unit = models.BooleanField(default=False)

    class Meta:
        verbose_name = "unit conversion"
        ordering: ClassVar[list[str]] = ["item", "factor"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["item", "unit_code"], name="pharmacy_unit_unique"),
            models.CheckConstraint(condition=Q(factor__gt=0), name="pharmacy_unit_factor_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.unit_code} = {self.factor}"


class StoreKind(models.TextChoices):
    MAIN = "main", "Main store"
    PHARMACY = "pharmacy", "Pharmacy"
    LAB = "lab", "Laboratory"
    WARD = "ward", "Ward or department"
    QUARANTINE = "quarantine", "Quarantine"
    OTHER = "other", "Other"


@track_history()
class Store(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    kind = models.CharField(max_length=20, choices=StoreKind.choices, default=StoreKind.PHARMACY)
    department = models.ForeignKey(
        "core.Department", on_delete=models.PROTECT, null=True, blank=True, related_name="stores"
    )
    allows_dispense = models.BooleanField(default=False)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "store"
        ordering: ClassVar[list[str]] = ["code"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", StoreKind, "pharmacy_store_kind_valid"),
            # Batches on hold may move to quarantine because nothing is given out there.
            models.CheckConstraint(
                condition=~Q(kind=StoreKind.QUARANTINE) | Q(allows_dispense=False),
                name="pharmacy_store_quarantine_never_dispenses",
            ),
        ]

    def __str__(self) -> str:
        return self.name_en or self.code

    @property
    def only_stores(self) -> bool:
        """Nothing is given out here, so a batch on hold may come (ADR 0037). A ward or a
        laboratory uses what it has even where ``allows_dispense`` is off."""
        return self.kind in (StoreKind.MAIN, StoreKind.QUARANTINE) and not self.allows_dispense


@track_history()
class Supplier(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name_ar = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200)
    contact_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.CharField(max_length=300, blank=True)
    tax_no = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "supplier"
        ordering: ClassVar[list[str]] = ["code"]

    def __str__(self) -> str:
        return self.name_en or self.code


@track_history()
class Batch(models.Model):
    """A lot of an item with its expiry and cost per base unit (FEATURES 8.2)."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="batches")
    batch_no = models.CharField(max_length=60)
    expiry_date = models.DateField()
    unit_cost = cost_field(help_text="Cost per base unit.")
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="batches"
    )
    received_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "batch"
        verbose_name_plural = "batches"
        ordering: ClassVar[list[str]] = ["item", "expiry_date", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["item", "batch_no", "expiry_date"], name="pharmacy_batch_unique"
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0), name="pharmacy_batch_cost_non_negative"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["item", "expiry_date"], name="pharmacy_batch_fefo_idx"),
            models.Index(fields=["expiry_date"], name="pharmacy_batch_expiry_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.batch_no} exp {self.expiry_date}"


class MoveKind(models.TextChoices):
    RECEIPT = "receipt", "Goods receipt"
    DISPENSE = "dispense", "Dispense"
    ADJUSTMENT = "adjustment", "Adjustment"
    TRANSFER_OUT = "transfer_out", "Transfer out"
    TRANSFER_IN = "transfer_in", "Transfer in"
    COUNT_CORRECTION = "count_correction", "Count correction"
    RETURN = "return", "Return"


_STOCK_BALANCE_SQL = """
    IF NOT EXISTS (
        SELECT 1 FROM pharmacy_batch b WHERE b.id = NEW.batch_id AND b.item_id = NEW.item_id
    ) THEN
        RAISE EXCEPTION 'STOCK_ITEM_MISMATCH: batch % does not belong to item %',
            NEW.batch_id, NEW.item_id;
    END IF;
    -- A zero row first (always valid), then the signed change: the CHECK (qty_base >= 0)
    -- judges the resulting balance, and the UPDATE row lock serializes concurrent moves.
    INSERT INTO pharmacy_stockbalance (item_id, batch_id, store_id, qty_base, updated_at)
    VALUES (NEW.item_id, NEW.batch_id, NEW.store_id, 0, now())
    ON CONFLICT (batch_id, store_id) DO NOTHING;
    UPDATE pharmacy_stockbalance
       SET qty_base = qty_base + NEW.qty_base, updated_at = now()
     WHERE batch_id = NEW.batch_id AND store_id = NEW.store_id;
    RETURN NULL;
"""


def _held_sql(batch: str, store: str) -> str:
    """SQL: a hold on ``batch`` that nobody released covers ``store``."""
    return f"""EXISTS (
        SELECT 1 FROM pharmacy_batchhold h
         WHERE h.batch_id = {batch} AND (h.store_id IS NULL OR h.store_id = {store})
           AND NOT EXISTS (SELECT 1 FROM pharmacy_batchholdrelease r WHERE r.hold_id = h.id))"""  # noqa: S608


# ADR 0037: a batch on hold does not leave to a patient or to another store. Corrections of
# the count, write-offs and returns to the supplier (adjustments) stay possible, and so does
# what comes back. The batch row is read FOR SHARE: a hold being placed (FOR NO KEY UPDATE, in
# ``hold_guard``) and a move of the same batch take turns, so whichever commits first is seen
# by the other. Services take the same lock before; this is the backstop.
_BATCH_NOT_ON_HOLD_SQL = f"""
    IF NEW.kind NOT IN ('dispense', 'transfer_out', 'transfer_in') THEN
        RETURN NEW;
    END IF;
    PERFORM 1 FROM pharmacy_batch b WHERE b.id = NEW.batch_id FOR SHARE;
    SELECT t.from_store_id, s.kind IN ('main', 'quarantine') AND NOT s.allows_dispense
      INTO origin, only_stores
      FROM pharmacy_stocktransfer t JOIN pharmacy_store s ON s.id = t.to_store_id
     WHERE NEW.source_type = 'transfer' AND t.id = NEW.source_id;
    IF NEW.kind = 'transfer_in' THEN
        -- Units of a batch held where they came from arrive held: the hold goes with them.
        IF origin IS NOT NULL AND {_held_sql("NEW.batch_id", "origin")}
           AND NOT {_held_sql("NEW.batch_id", "NEW.store_id")} THEN
            RAISE EXCEPTION 'BATCH_ON_HOLD: batch % arrives in store % without its hold',
                NEW.batch_id, NEW.store_id;
        END IF;
    ELSIF {_held_sql("NEW.batch_id", "NEW.store_id")}
          AND NOT (NEW.kind = 'transfer_out'
                   AND coalesce(only_stores, false)) THEN
        RAISE EXCEPTION 'BATCH_ON_HOLD: batch % is on hold in store %',
            NEW.batch_id, NEW.store_id;
    END IF;
    RETURN NEW;
"""  # noqa: S608


class StockMove(models.Model):
    """Append-only stock ledger row, quantity in base units (signed)."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="moves")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="moves")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="moves")
    qty_base = quantity_field()
    kind = models.CharField(max_length=20, choices=MoveKind.choices)
    source_type = models.CharField(
        max_length=40, help_text="Document kind, e.g. dispense_line, receipt_line, count_line."
    )
    source_id = models.BigIntegerField(null=True, blank=True)
    unit_cost = cost_field(help_text="Batch cost per base unit at the time of the move.")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    moved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "stock move"
        ordering: ClassVar[list[str]] = ["-moved_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", MoveKind, "pharmacy_move_kind_valid"),
            models.CheckConstraint(
                condition=(Q(kind__in=["receipt", "transfer_in"]) & Q(qty_base__gt=0))
                | (Q(kind__in=["dispense", "transfer_out"]) & Q(qty_base__lt=0))
                | (Q(kind__in=["adjustment", "count_correction", "return"]) & ~Q(qty_base=0)),
                name="pharmacy_move_sign_matches_kind",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0), name="pharmacy_move_cost_non_negative"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["item", "store", "moved_at"], name="pharmacy_move_item_idx"),
            models.Index(fields=["source_type", "source_id"], name="pharmacy_move_source_idx"),
            models.Index(fields=["kind", "moved_at"], name="pharmacy_move_kind_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            append_only(),
            pgtrigger.Trigger(
                name="stock_balance",
                when=pgtrigger.After,
                operation=pgtrigger.Insert,
                func=_STOCK_BALANCE_SQL,
            ),
            pgtrigger.Trigger(
                name="batch_not_on_hold",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                declare=[("origin", "bigint"), ("only_stores", "boolean")],
                func=_BATCH_NOT_ON_HOLD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.qty_base} of {self.item_id}"


class StockBalance(models.Model):
    """On-hand per batch and store, maintained only by the ``stock_balance`` trigger."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="balances")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="balances")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="balances")
    qty_base = quantity_field()
    updated_at = models.DateTimeField()

    class Meta:
        verbose_name = "stock balance"
        ordering: ClassVar[list[str]] = ["item", "store", "batch"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["batch", "store"], name="pharmacy_balance_unique"),
            # Invariant 5: stock never goes negative.
            models.CheckConstraint(
                condition=Q(qty_base__gte=0), name="pharmacy_balance_never_negative"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["item", "store"], name="pharmacy_balance_item_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            protect_when(
                "balance_only_from_moves",
                code="STOCK_BALANCE_DERIVED",
                message="stock balances change only through stock moves",
                # WHEN runs before the trigger body: depth 0 = a statement from a client,
                # depth 1 = the INSERT ... ON CONFLICT issued by StockMove's trigger.
                condition=pgtrigger.Condition("pg_trigger_depth() = 0"),
                operation=pgtrigger.Insert | pgtrigger.Update | pgtrigger.Delete,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.batch_id}@{self.store_id}: {self.qty_base}"


# --- Dispensing ----------------------------------------------------------------------------


class Dispense(models.Model):
    """One dispensing event for a visit (paid or authorized drug lines). Append-only."""

    number = models.CharField(max_length=30, unique=True)
    visit = models.ForeignKey("visits.Visit", on_delete=models.PROTECT, related_name="dispenses")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="dispenses")
    dispensed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    dispensed_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = "dispense"
        ordering: ClassVar[list[str]] = ["-dispensed_at", "-id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["visit"], name="pharmacy_dispense_visit_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [append_only()]

    def __str__(self) -> str:
        return self.number


class DispenseLine(models.Model):
    dispense = models.ForeignKey(Dispense, on_delete=models.PROTECT, related_name="lines")
    service_line = models.ForeignKey(
        "orders.ServiceLine", on_delete=models.PROTECT, related_name="dispense_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(
        UnitConversion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    quantity_units = quantity_field(help_text="Quantity in the chosen unit.")
    qty_base = quantity_field()
    batch_override = models.BooleanField(
        default=False, help_text="Pharmacist chose another batch than the FEFO suggestion."
    )
    override_reason = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        limit_choices_to={"category": "override"},
    )
    override_note = models.CharField(max_length=300, blank=True)
    stock_move = models.OneToOneField(
        StockMove, on_delete=models.PROTECT, related_name="dispense_line"
    )

    class Meta:
        verbose_name = "dispense line"
        ordering: ClassVar[list[str]] = ["dispense", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(quantity_units__gt=0) & Q(qty_base__gt=0),
                name="pharmacy_dispenseline_qty_positive",
            ),
            models.CheckConstraint(
                condition=Q(batch_override=False) | Q(override_reason__isnull=False),
                name="pharmacy_dispenseline_override_reason",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            append_only(),
            # Invariants 1 and 5: stock leaves only for an open line of the dispense's visit
            # that is paid or under an unrevoked authorization of that visit, and never for
            # more units than the line still has (credited units are never given).
            pgtrigger.Trigger(
                name="dispense_line_eligible",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                declare=[("line", "record")],
                func="""
                    SELECT sl.id, sl.visit_id, sl.quantity, sl.billing_status,
                           sl.fulfilment_status, sl.authorization_id, sl.kind,
                           sl.unconfirmed_money
                      INTO line FROM orders_serviceline sl WHERE sl.id = NEW.service_line_id;
                    IF line.fulfilment_status NOT IN ('pending', 'in_progress') OR NOT (
                        line.billing_status = 'settled' OR EXISTS (
                            SELECT 1 FROM orders_performauthorization a
                             WHERE a.id = line.authorization_id AND a.revoked_at IS NULL
                               AND a.visit_id = line.visit_id)
                    ) THEN
                        RAISE EXCEPTION
                            'LINE_NOT_ELIGIBLE: service line % is not paid nor authorized', line.id;
                    END IF;
                    -- ADR 0033: no stock leaves for a kind that needs confirmed money while
                    -- its transfer is unconfirmed, the rest of a started line included.
                    IF line.billing_status = 'settled' AND line.unconfirmed_money
                       AND EXISTS (SELECT 1 FROM core_policy p
                                    WHERE jsonb_exists(p.confirmed_money_kinds, line.kind))
                       AND NOT EXISTS (
                           SELECT 1 FROM orders_performauthorization a
                            WHERE a.id = line.authorization_id AND a.revoked_at IS NULL
                              AND a.visit_id = line.visit_id) THEN
                        RAISE EXCEPTION
                            'LINE_AWAITING_CONFIRMATION: the money of service line % is not'
                            ' confirmed', line.id;
                    END IF;
                    IF line.visit_id IS DISTINCT FROM (
                        SELECT d.visit_id FROM pharmacy_dispense d WHERE d.id = NEW.dispense_id
                    ) THEN
                        RAISE EXCEPTION 'LINE_NOT_ON_VISIT: service line % is on another visit',
                            line.id;
                    END IF;
                    IF NEW.qty_base + coalesce((
                        SELECT sum(x.qty_base) FROM pharmacy_dispenseline x
                         WHERE x.service_line_id = NEW.service_line_id), 0)
                       > line.quantity - coalesce((
                        SELECT sum(cl.quantity) FROM billing_creditnoteline cl
                          JOIN billing_creditnote cn ON cn.id = cl.credit_note_id
                          JOIN billing_invoiceline il ON il.id = cl.invoice_line_id
                         WHERE il.service_line_id = NEW.service_line_id AND il.frozen
                           AND cn.status = 'approved'), 0) THEN
                        RAISE EXCEPTION
                            'DISPENSE_EXCEEDS_LINE: more than service line % still needs', line.id;
                    END IF;
                    RETURN NEW;
                """,
            ),
            # Invariant 5 and ARCHITECTURE 4.8: an expired batch is never dispensed. A batch is
            # usable through its expiry date, judged on the center's calendar day of the
            # dispense (the service also applies Policy.min_days_left; this is the backstop).
            pgtrigger.Trigger(
                name="dispense_batch_not_expired",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                declare=[("expiry", "date"), ("dispensed_on", "date")],
                func="""
                    SELECT b.expiry_date INTO expiry
                      FROM pharmacy_batch b WHERE b.id = NEW.batch_id;
                    SELECT (d.dispensed_at AT TIME ZONE '@TZ@')::date
                      INTO dispensed_on
                      FROM pharmacy_dispense d WHERE d.id = NEW.dispense_id;
                    IF expiry < dispensed_on THEN
                        RAISE EXCEPTION
                            'BATCH_EXPIRED: batch % expired on %, dispensed on %',
                            NEW.batch_id, expiry, dispensed_on;
                    END IF;
                    RETURN NEW;
                """.replace("@TZ@", CENTER_TIME_ZONE),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.dispense_id}: {self.qty_base} of {self.item_id}"


class DispenseReturn(models.Model):
    """Units a patient brought back, put back on the shelf (``return`` stock move).

    Linked to the dispensed line it reverses and, when the units were refunded, to the credit
    note that took them off the bill (FEATURES 8.4; invariants 4 and 5). Append-only.
    """

    number = models.CharField(max_length=30, unique=True)
    dispense_line = models.ForeignKey(
        DispenseLine, on_delete=models.PROTECT, related_name="returns"
    )
    credit_note = models.ForeignKey(
        "billing.CreditNote",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stock_returns",
    )
    qty_base = quantity_field()
    reason_code = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"category": "stock_adjust"},
    )
    note = models.CharField(max_length=300, blank=True)
    returned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The second person who approved returning units of a billed line (ADR 0018).",
    )
    returned_at = models.DateTimeField(auto_now_add=True)
    stock_move = models.OneToOneField(
        StockMove, on_delete=models.PROTECT, related_name="dispense_return"
    )

    class Meta:
        verbose_name = "dispense return"
        ordering: ClassVar[list[str]] = ["-returned_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(qty_base__gt=0), name="pharmacy_dispensereturn_qty_positive"
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("returned_by")),
                name="pharmacy_dispensereturn_second_approver",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [truncate_guard(), append_only()]

    def __str__(self) -> str:
        return self.number


# --- Goods receipts ------------------------------------------------------------------------


class ReceiptStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


@track_history()
class GoodsReceipt(models.Model):
    """Goods received from a supplier against its invoice (FEATURES 8.5)."""

    number = models.CharField(max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="receipts")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="receipts")
    supplier_invoice_no = models.CharField(max_length=60, blank=True)
    supplier_invoice_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=ReceiptStatus.choices, default=ReceiptStatus.DRAFT
    )
    total_cost = money_field(default=0)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "goods receipt"
        ordering: ClassVar[list[str]] = ["-created_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("status", ReceiptStatus, "pharmacy_receipt_status_valid"),
            models.CheckConstraint(
                condition=Q(total_cost__gte=0), name="pharmacy_receipt_total_non_negative"
            ),
            models.CheckConstraint(
                condition=~Q(status=ReceiptStatus.POSTED)
                | Q(posted_by__isnull=False, posted_at__isnull=False),
                name="pharmacy_receipt_post_documented",
            ),
            models.UniqueConstraint(
                fields=["supplier", "supplier_invoice_no"],
                condition=~Q(supplier_invoice_no="") & ~Q(status=ReceiptStatus.CANCELLED),
                name="pharmacy_receipt_supplier_invoice_once",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            protect_when(
                "receipt_final",
                code="DOCUMENT_FINAL",
                message="posted or cancelled receipts never change",
                condition=pgtrigger.Q(old__status__in=["posted", "cancelled"]),
            ),
        ]

    def __str__(self) -> str:
        return self.number


@track_history()
class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch_no = models.CharField(max_length=60)
    expiry_date = models.DateField()
    batch = models.ForeignKey(
        Batch, on_delete=models.PROTECT, null=True, blank=True, related_name="receipt_lines"
    )
    unit = models.ForeignKey(
        UnitConversion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    quantity_units = quantity_field()
    qty_base = quantity_field()
    unit_cost = cost_field(help_text="Cost per base unit.")
    line_total = money_field()

    class Meta:
        verbose_name = "goods receipt line"
        ordering: ClassVar[list[str]] = ["receipt", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(quantity_units__gt=0) & Q(qty_base__gt=0),
                name="pharmacy_receiptline_qty_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0) & Q(line_total__gte=0),
                name="pharmacy_receiptline_cost_non_negative",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            parent_must_be_editable(
                "line_needs_draft_receipt",
                code="DOCUMENT_FINAL",
                parent_table="pharmacy_goodsreceipt",
                fk_column="receipt_id",
                editable_condition="p.status = 'draft'",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.receipt_id}: {self.qty_base} of {self.item_id}"


# --- Adjustments, counts, transfers -------------------------------------------------------


class AdjustmentStatus(models.TextChoices):
    DRAFT = "draft", "Awaiting approval"
    APPROVED = "approved", "Approved and posted"
    REJECTED = "rejected", "Rejected"


@track_history()
class StockAdjustment(models.Model):
    """Stock correction with a reason and supervisor approval (FEATURES 8.6)."""

    number = models.CharField(max_length=30, unique=True)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="adjustments")
    reason_code = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"category": "stock_adjust"},
    )
    receipt = models.ForeignKey(
        GoodsReceipt,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="returns",
        help_text="Set when goods of this receipt go back to its supplier (ADR 0036).",
    )
    note = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=AdjustmentStatus.choices, default=AdjustmentStatus.DRAFT
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)

    class Meta:
        verbose_name = "stock adjustment"
        ordering: ClassVar[list[str]] = ["-requested_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("status", AdjustmentStatus, "pharmacy_adjustment_status_valid"),
            models.CheckConstraint(
                condition=Q(status=AdjustmentStatus.DRAFT)
                | Q(decided_by__isnull=False, decided_at__isnull=False),
                name="pharmacy_adjustment_decision_documented",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            protect_when(
                "adjustment_final",
                code="DOCUMENT_FINAL",
                message="decided adjustments never change",
                condition=pgtrigger.Q(old__status__in=["approved", "rejected"]),
            ),
        ]

    def __str__(self) -> str:
        return self.number


@track_history()
class StockAdjustmentLine(models.Model):
    adjustment = models.ForeignKey(StockAdjustment, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="+")
    qty_base = quantity_field(help_text="Signed change in base units.")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "stock adjustment line"
        ordering: ClassVar[list[str]] = ["adjustment", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~Q(qty_base=0), name="pharmacy_adjustmentline_non_zero"
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            parent_must_be_editable(
                "line_needs_draft_adjustment",
                code="DOCUMENT_FINAL",
                parent_table="pharmacy_stockadjustment",
                fk_column="adjustment_id",
                editable_condition="p.status = 'draft'",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.adjustment_id}: {self.qty_base} of {self.batch_id}"


class CountStatus(models.TextChoices):
    OPEN = "open", "Counting"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


@track_history()
class StockCount(models.Model):
    """A stock count session: book vs counted, posting count corrections (FEATURES 8.7)."""

    number = models.CharField(max_length=30, unique=True)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="counts")
    status = models.CharField(max_length=20, choices=CountStatus.choices, default=CountStatus.OPEN)
    note = models.TextField(blank=True)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    started_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "stock count"
        ordering: ClassVar[list[str]] = ["-started_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("status", CountStatus, "pharmacy_count_status_valid"),
            models.CheckConstraint(
                condition=~Q(status=CountStatus.POSTED)
                | Q(posted_by__isnull=False, posted_at__isnull=False),
                name="pharmacy_count_post_documented",
            ),
            models.UniqueConstraint(
                fields=["store"],
                condition=Q(status=CountStatus.OPEN),
                name="pharmacy_count_one_open_per_store",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            protect_when(
                "count_final",
                code="DOCUMENT_FINAL",
                message="posted or cancelled counts never change",
                condition=pgtrigger.Q(old__status__in=["posted", "cancelled"]),
            ),
        ]

    def __str__(self) -> str:
        return self.number


@track_history()
class StockCountLine(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="+")
    book_qty = quantity_field(help_text="On-hand when the count started (base units).")
    counted_qty = quantity_field(null=True, blank=True)
    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    counted_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "stock count line"
        ordering: ClassVar[list[str]] = ["count", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["count", "batch"], name="pharmacy_countline_unique"),
            models.CheckConstraint(
                condition=Q(book_qty__gte=0)
                & (Q(counted_qty__isnull=True) | Q(counted_qty__gte=0)),
                name="pharmacy_countline_qty_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(counted_qty__isnull=True)
                | Q(counted_by__isnull=False, counted_at__isnull=False),
                name="pharmacy_countline_count_documented",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            parent_must_be_editable(
                "line_needs_open_count",
                code="DOCUMENT_FINAL",
                parent_table="pharmacy_stockcount",
                fk_column="count_id",
                editable_condition="p.status = 'open'",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.count_id}: {self.batch_id}"


class TransferStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SENT = "sent", "Sent"
    RECEIVED = "received", "Received"
    CANCELLED = "cancelled", "Cancelled"


@track_history()
class StockTransfer(models.Model):
    """Internal transfer between stores (FEATURES 8.10, V1?)."""

    number = models.CharField(max_length=30, unique=True)
    from_store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="transfers_out")
    to_store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="transfers_in")
    status = models.CharField(
        max_length=20, choices=TransferStatus.choices, default=TransferStatus.DRAFT
    )
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    received_at = models.DateTimeField(null=True, blank=True)
    shortage_reason = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        limit_choices_to={"category": "stock_adjust"},
        help_text="Why units sent did not arrive (lost or damaged in transit).",
    )
    shortage_note = models.CharField(max_length=300, blank=True)
    shortage_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_note = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "stock transfer"
        ordering: ClassVar[list[str]] = ["-created_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("status", TransferStatus, "pharmacy_transfer_status_valid"),
            models.CheckConstraint(
                condition=~Q(from_store=F("to_store")), name="pharmacy_transfer_distinct_stores"
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[TransferStatus.SENT, TransferStatus.RECEIVED])
                | Q(sent_by__isnull=False, sent_at__isnull=False),
                name="pharmacy_transfer_send_documented",
            ),
            models.CheckConstraint(
                condition=~Q(status=TransferStatus.RECEIVED)
                | Q(received_by__isnull=False, received_at__isnull=False),
                name="pharmacy_transfer_receipt_documented",
            ),
            # Invariant 4: a transit shortage records reason and approver.
            models.CheckConstraint(
                condition=Q(shortage_reason__isnull=True)
                | Q(status=TransferStatus.RECEIVED, shortage_approved_by__isnull=False),
                name="pharmacy_transfer_shortage_documented",
            ),
            # A transfer cancelled after it was sent (its stock went back) says who and why.
            models.CheckConstraint(
                condition=~Q(status=TransferStatus.CANCELLED)
                | Q(sent_at__isnull=True)
                | (Q(cancelled_by__isnull=False, cancelled_at__isnull=False) & ~Q(cancel_note="")),
                name="pharmacy_transfer_cancel_documented",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            protect_when(
                "transfer_final",
                code="DOCUMENT_FINAL",
                message="received or cancelled transfers never change",
                condition=pgtrigger.Q(old__status__in=["received", "cancelled"]),
            ),
        ]

    def __str__(self) -> str:
        return self.number


@track_history()
class StockTransferLine(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="+")
    qty_base = quantity_field()

    class Meta:
        verbose_name = "stock transfer line"
        ordering: ClassVar[list[str]] = ["transfer", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(qty_base__gt=0), name="pharmacy_transferline_qty_positive"
            ),
            models.UniqueConstraint(
                fields=["transfer", "batch"], name="pharmacy_transferline_batch_once"
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            parent_must_be_editable(
                "line_needs_draft_transfer",
                code="DOCUMENT_FINAL",
                parent_table="pharmacy_stocktransfer",
                fk_column="transfer_id",
                editable_condition="p.status = 'draft'",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.transfer_id}: {self.qty_base} of {self.batch_id}"


# --- Batch holds and the temperature log (ADR 0037) -----------------------------------------


@track_history()
class TemperaturePoint(models.Model):
    """A place whose temperature is read by hand: a fridge, a freezer or a whole store."""

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="temperature_points")
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    storage = models.CharField(
        max_length=10,
        choices=Storage.choices,
        default=Storage.FRIDGE,
        help_text="Items of the store with this storage are the ones an excursion affects.",
    )
    min_c = models.DecimalField(max_digits=4, decimal_places=1)
    max_c = models.DecimalField(max_digits=4, decimal_places=1)
    check_every_hours = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="How often it should be read; empty = no gaps are shown.",
    )
    expected_since = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Readings are expected from this moment on; no gap is shown before it.",
    )
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "temperature point"
        ordering: ClassVar[list[str]] = ["store", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("storage", Storage, "pharmacy_temppoint_storage_valid"),
            models.CheckConstraint(
                condition=Q(min_c__lt=F("max_c")), name="pharmacy_temppoint_limits_ordered"
            ),
            models.CheckConstraint(
                condition=Q(check_every_hours__isnull=True)
                | Q(check_every_hours__gte=1, check_every_hours__lte=168),
                name="pharmacy_temppoint_interval_range",
            ),
            models.CheckConstraint(
                condition=Q(check_every_hours__isnull=True) | Q(expected_since__isnull=False),
                name="pharmacy_temppoint_expected_since",
            ),
        ]

    def __str__(self) -> str:
        return self.name_en or self.name_ar


class TemperatureReading(models.Model):
    """One reading of a thermometer. Append-only: a wrong one is corrected by another.

    The limits in force are kept with it, so changing a place's limits never turns an old
    reading into an excursion, or an old excursion into a good reading.
    """

    point = models.ForeignKey(TemperaturePoint, on_delete=models.PROTECT, related_name="readings")
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1)
    min_c = models.DecimalField(max_digits=4, decimal_places=1)
    max_c = models.DecimalField(max_digits=4, decimal_places=1)
    read_at = models.DateTimeField(help_text="When the thermometer was read.")
    recorded_at = models.DateTimeField(help_text="When it was entered (the server's clock).")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    note = models.CharField(max_length=300, blank=True)
    corrects = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="corrected_by"
    )

    class Meta:
        verbose_name = "temperature reading"
        ordering: ClassVar[list[str]] = ["-read_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(read_at__lte=F("recorded_at")), name="pharmacy_reading_not_in_future"
            ),
            models.CheckConstraint(
                condition=Q(min_c__lt=F("max_c")), name="pharmacy_reading_limits_ordered"
            ),
            models.CheckConstraint(
                condition=Q(corrects__isnull=True) | ~Q(note=""),
                name="pharmacy_reading_correction_explained",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["point", "read_at"], name="pharmacy_reading_log_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            append_only(),
            pgtrigger.Trigger(
                name="correction_same_point",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                condition=pgtrigger.Q(new__corrects__isnull=False),
                func="""
                    IF NEW.point_id IS DISTINCT FROM (
                        SELECT r.point_id FROM pharmacy_temperaturereading r
                         WHERE r.id = NEW.corrects_id
                    ) THEN
                        RAISE EXCEPTION
                            'READING_CORRECTION_INVALID: reading % belongs to another place',
                            NEW.corrects_id;
                    END IF;
                    RETURN NEW;
                """,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.point_id}: {self.temperature_c} at {self.read_at:%Y-%m-%d %H:%M}"


class ReviewDecision(models.TextChoices):
    HELD = "held", "Items held"
    NOT_HELD = "not_held", "Nothing held"


class TemperatureReview(models.Model):
    """What a person decided after an excursion or a gap at a place. Append-only.

    It answers every excursion of the place entered up to ``through``. The system proposes
    the items kept there; which of them are held, and why the others are not, is this person's
    decision.
    """

    point = models.ForeignKey(TemperaturePoint, on_delete=models.PROTECT, related_name="reviews")
    through = models.ForeignKey(
        TemperatureReading,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The last reading the person had seen.",
    )
    decision = models.CharField(max_length=10, choices=ReviewDecision.choices)
    note = models.CharField(max_length=500, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField()

    class Meta:
        verbose_name = "temperature review"
        ordering: ClassVar[list[str]] = ["-decided_at", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("decision", ReviewDecision, "pharmacy_tempreview_decision_valid"),
            models.CheckConstraint(
                condition=Q(decision=ReviewDecision.HELD) | ~Q(note=""),
                name="pharmacy_tempreview_not_held_explained",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [truncate_guard(), append_only()]

    def __str__(self) -> str:
        return f"{self.point_id}: {self.decision}"


class BatchHold(models.Model):
    """A batch that must not be given out: in one store, or everywhere when ``store`` is
    empty. Append-only; it ends with a :class:`BatchHoldRelease`.

    A batch may be held for several reasons at once and is free only when each was released.
    A hold of one store goes with its units: when they arrive in another store the service
    places the same hold there, in the name of whoever placed the first (``follows``).
    """

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="holds")
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reason_code = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"category": "batch_hold"},
    )
    note = models.CharField(max_length=500, blank=True)
    placed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    placed_at = models.DateTimeField()
    follows = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="followers",
        help_text="The first hold, when this one came with units moved from its store.",
    )
    review = models.ForeignKey(
        TemperatureReview, on_delete=models.PROTECT, null=True, blank=True, related_name="holds"
    )

    class Meta:
        verbose_name = "batch hold"
        ordering: ClassVar[list[str]] = ["-placed_at", "-id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["batch", "store"], name="pharmacy_hold_batch_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            append_only(),
            pgtrigger.Trigger(
                name="hold_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                func="""
                    -- Waits for a move of this batch under way, and makes the next one wait.
                    PERFORM 1 FROM pharmacy_batch b
                      WHERE b.id = NEW.batch_id FOR NO KEY UPDATE;
                    IF NEW.follows_id IS NOT NULL AND NOT EXISTS (
                        SELECT 1 FROM pharmacy_batchhold f
                         WHERE f.id = NEW.follows_id AND f.batch_id = NEW.batch_id
                           AND f.placed_by_id = NEW.placed_by_id AND f.follows_id IS NULL
                    ) THEN
                        RAISE EXCEPTION 'HOLD_INVALID: hold % is not the first one of batch %',
                            NEW.follows_id, NEW.batch_id;
                    END IF;
                    RETURN NEW;
                """,
            ),
        ]

    def __str__(self) -> str:
        return f"hold {self.pk} of batch {self.batch_id}"


class BatchHoldRelease(models.Model):
    """The end of a hold: who gave the batch back, when and why. Append-only, one per hold."""

    hold = models.OneToOneField(BatchHold, on_delete=models.PROTECT, related_name="release")
    reason_code = models.ForeignKey(
        "core.ReasonCode",
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"category": "batch_release"},
    )
    note = models.CharField(max_length=500, blank=True)
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    released_at = models.DateTimeField()

    class Meta:
        verbose_name = "batch hold release"
        ordering: ClassVar[list[str]] = ["-released_at", "-id"]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            append_only(),
            pgtrigger.Trigger(
                name="release_second_person",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert,
                func="""
                    IF coalesce((SELECT p.hold_release_second_person FROM core_policy p LIMIT 1),
                                true)
                       AND EXISTS (
                           SELECT 1 FROM pharmacy_batchhold h
                            WHERE h.id = NEW.hold_id AND h.placed_by_id = NEW.released_by_id)
                    THEN
                        RAISE EXCEPTION
                            'HOLD_RELEASE_SELF: hold % is released by who placed it', NEW.hold_id;
                    END IF;
                    RETURN NEW;
                """,
            ),
        ]

    def __str__(self) -> str:
        return f"release of hold {self.hold_id}"
