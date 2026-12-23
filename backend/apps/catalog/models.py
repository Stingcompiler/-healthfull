"""Service catalog, price lists, payers and coverage rules (FEATURES 5.1-5.8, 11.1).

Prices are looked up from the ``PriceListVersion`` effective at the invoice's approval moment
for the line's payer price list (cash list when the payer has none) and frozen on the invoice
line (invariant 6). Coverage per line comes from the most specific active ``CoverageRule``
(service, then service kind, then payer default); an ``Exclusion`` routes the line 100% to the
patient (ARCHITECTURE 4.5, ``domain/coverage.py``).

Database backstops for invariant 6 (the services refuse first): a price list version that
priced a frozen invoice line never changes (its prices, list or start) and is never deleted;
a version's start never moves once it is effective, nor into the past; no version is added
(or moved) to a moment at or before the approval of an invoice that an earlier version of the
list priced. A new or moved start locks the price list, and a price edit locks the version;
invoice approval locks both for share before it reads the clock, so neither can interleave
with an approval (ADR 0031).
"""

from __future__ import annotations

from datetime import time
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import pgtrigger
from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Q
from django.db.models.lookups import Exact

from apps.core.db import (
    CENTER_TIME_ZONE,
    CenterDate,
    CenterTime,
    choice_check,
    money_field,
    percent_field,
    track_history,
)
from domain.pricing import day_start

_VERSION_USED_SQL = """
    SELECT 1 FROM billing_invoiceline il WHERE il.price_list_version_id = {version} AND il.frozen
"""

#: A version of list L starting at moment t is "the list effective" from t on. If a frozen line
#: of L was priced at or after t by an earlier version, inserting (or moving a version to) t
#: would rewrite which prices were effective when that invoice was approved. ``approved_at`` is
#: the moment the lines were priced (``billing.services.approve_invoice``).
_REWRITES_HISTORY_SQL = """
    SELECT 1 FROM billing_invoiceline il
      JOIN billing_invoice i ON i.id = il.invoice_id
      JOIN catalog_pricelistversion v ON v.id = il.price_list_version_id
     WHERE il.frozen AND v.price_list_id = NEW.price_list_id
       AND v.starts_at < NEW.starts_at AND i.approved_at >= NEW.starts_at
"""

_CENTER_TZ = ZoneInfo(CENTER_TIME_ZONE)

#: A start given only as a day (``effective_from`` alone) is the first moment of that day in the
#: center's time zone: the meaning every version had before ``starts_at`` existed. Moving only
#: the day of a planned version moves its start with it.
_DAY_START_SQL = f"""
    IF TG_OP <> 'DELETE' THEN
        IF NEW.starts_at IS NULL OR (
            TG_OP = 'UPDATE' AND NEW.starts_at = OLD.starts_at
            AND NEW.effective_from IS DISTINCT FROM OLD.effective_from
        ) THEN
            NEW.starts_at := NEW.effective_from::timestamp AT TIME ZONE '{CENTER_TIME_ZONE}';
        END IF;
    END IF;
"""

_VERSION_GUARD_SQL = (
    _DAY_START_SQL
    + """
    IF TG_OP = 'INSERT' THEN
        PERFORM 1 FROM catalog_pricelist p WHERE p.id = NEW.price_list_id FOR NO KEY UPDATE;
        IF EXISTS ("""
    + _REWRITES_HISTORY_SQL
    + """) THEN
            RAISE EXCEPTION
                'PRICE_VERSION_BACKDATED: a version from % would reprice frozen invoices',
                NEW.starts_at;
        END IF;
        RETURN NEW;
    END IF;
    PERFORM 1 FROM catalog_pricelistversion v WHERE v.id = OLD.id FOR UPDATE;
    IF EXISTS ("""
    + _VERSION_USED_SQL.format(version="OLD.id")
    + """) AND (TG_OP = 'DELETE'
                OR NEW.price_list_id IS DISTINCT FROM OLD.price_list_id
                OR NEW.starts_at IS DISTINCT FROM OLD.starts_at) THEN
        RAISE EXCEPTION 'PRICE_VERSION_LOCKED: version % priced approved invoices', OLD.id;
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.starts_at IS DISTINCT FROM OLD.starts_at
                             OR NEW.price_list_id IS DISTINCT FROM OLD.price_list_id) THEN
        PERFORM 1 FROM catalog_pricelist p WHERE p.id = NEW.price_list_id FOR NO KEY UPDATE;
        IF OLD.starts_at <= clock_timestamp() OR NEW.starts_at < now() THEN
            RAISE EXCEPTION 'PRICE_VERSION_LOCKED: version % is effective; its start is fixed',
                OLD.id;
        END IF;
        IF EXISTS ("""
    + _REWRITES_HISTORY_SQL
    + """) THEN
            RAISE EXCEPTION
                'PRICE_VERSION_BACKDATED: a version from % would reprice frozen invoices',
                NEW.starts_at;
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
"""
)

#: Prices of a version that priced a frozen line never change and are never removed. A price
#: may still be added for a service the version did not list: no invoice line can have frozen
#: a price the version did not have.
_ITEM_GUARD_SQL = (
    """
    PERFORM 1 FROM catalog_pricelistversion v WHERE v.id = OLD.version_id FOR UPDATE;
    IF EXISTS ("""
    + _VERSION_USED_SQL.format(version="OLD.version_id")
    + """) THEN
        RAISE EXCEPTION 'PRICE_VERSION_LOCKED: version % priced approved invoices',
            OLD.version_id;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.version_id IS DISTINCT FROM OLD.version_id THEN
        PERFORM 1 FROM catalog_pricelistversion v WHERE v.id = NEW.version_id FOR UPDATE;
        IF EXISTS ("""
    + _VERSION_USED_SQL.format(version="NEW.version_id")
    + """) THEN
            RAISE EXCEPTION 'PRICE_VERSION_LOCKED: version % priced approved invoices',
                NEW.version_id;
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
"""
)


class ServiceKind(models.TextChoices):
    CONSULTATION = "consultation", "Consultation"
    LAB = "lab", "Laboratory test"
    PROCEDURE = "procedure", "Procedure"
    DRUG = "drug", "Drug"
    CONSUMABLE = "consumable", "Consumable"
    BED = "bed", "Bed day"


@track_history()
class ServiceCategory(models.Model):
    """Grouping for the catalog screens and reports (FEATURES 5.1)."""

    code = models.CharField(max_length=30, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    sort_order = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "service category"
        verbose_name_plural = "service categories"
        ordering: ClassVar[list[str]] = ["sort_order", "code"]

    def __str__(self) -> str:
        return self.name_en or self.code


@track_history()
class Service(models.Model):
    """Anything that can become a service line: consultation, test, procedure, drug, ..."""

    code = models.CharField(max_length=40, unique=True)
    name_ar = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=ServiceKind.choices, db_index=True)
    department = models.ForeignKey(
        "core.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="services",
        help_text="Performing department (revenue dimension).",
    )
    category = models.ForeignKey(
        ServiceCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="services",
    )
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    #: Its name appears under its department on the public website (never its price, ADR 0029 H).
    show_on_site = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "service"
        ordering: ClassVar[list[str]] = ["kind", "sort_order", "code"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", ServiceKind, "catalog_service_kind_valid"),
            models.CheckConstraint(
                condition=~Q(name_ar="") | ~Q(name_en=""), name="catalog_service_has_name"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["kind", "active"], name="catalog_service_kind_idx"),
            GinIndex(
                fields=["name_ar"], opclasses=["gin_trgm_ops"], name="catalog_service_name_ar_trgm"
            ),
            GinIndex(
                fields=["name_en"], opclasses=["gin_trgm_ops"], name="catalog_service_name_en_trgm"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name_en or self.name_ar}"


# --- Price lists ---------------------------------------------------------------------------


class PriceListKind(models.TextChoices):
    CASH = "cash", "Cash (self-pay)"
    PAYER = "payer", "Payer contract"


@track_history()
class PriceList(models.Model):
    """A named list of prices (cash, or one per payer contract). Prices live in versions."""

    code = models.CharField(max_length=30, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    kind = models.CharField(
        max_length=10, choices=PriceListKind.choices, default=PriceListKind.CASH
    )
    is_default = models.BooleanField(
        default=False, help_text="The cash list used when a line has no payer list."
    )
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "price list"
        ordering: ClassVar[list[str]] = ["code"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", PriceListKind, "catalog_pricelist_kind_valid"),
            models.UniqueConstraint(
                fields=["is_default"],
                condition=Q(is_default=True),
                name="catalog_pricelist_one_default",
            ),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(kind=PriceListKind.CASH, active=True),
                name="catalog_pricelist_default_is_active_cash",
            ),
        ]

    def __str__(self) -> str:
        return self.name_en or self.code


@track_history()
class PriceListVersion(models.Model):
    """Prices of one list from ``starts_at`` until the next version starts (FEATURES 5.2).

    ``starts_at`` alone decides which version is effective (ADR 0031). ``effective_from`` is
    its day in the center's time zone, kept for display, search and the import's dates. A
    dated version starts with its day; one that starts within a day was started at once, and
    records who did it and why. A bulk percentage update creates a new version from
    ``based_on``.
    """

    price_list = models.ForeignKey(PriceList, on_delete=models.PROTECT, related_name="versions")
    effective_from = models.DateField()
    starts_at = models.DateTimeField(
        help_text="The moment the prices take effect; the first moment of effective_from "
        "unless the version was started at once."
    )
    start_reason = models.CharField(
        max_length=300, blank=True, help_text="Why the version was started at once."
    )
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who started the version at once.",
    )
    based_on = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="derived_versions"
    )
    percent_change = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Bulk change applied to based_on, e.g. 15.00 for +15%.",
    )
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "price list version"
        ordering: ClassVar[list[str]] = ["price_list", "-starts_at"]
        get_latest_by = "starts_at"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["price_list", "starts_at"], name="catalog_pricelistversion_start_unique"
            ),
            models.CheckConstraint(
                condition=Q(effective_from=CenterDate("starts_at")),
                name="catalog_pricelistversion_day_of_start",
            ),
            models.CheckConstraint(
                condition=Exact(CenterTime("starts_at"), time.min)
                | (~Q(start_reason="") & Q(started_by__isnull=False)),
                name="catalog_pricelistversion_start_documented",
            ),
            models.CheckConstraint(
                condition=Q(percent_change__isnull=True) | Q(percent_change__gt=-100),
                name="catalog_pricelistversion_percent_valid",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            pgtrigger.Trigger(
                name="version_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert | pgtrigger.Update | pgtrigger.Delete,
                func=_VERSION_GUARD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.price_list_id} from {self.effective_from}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.starts_at is None:  # given only as a day: its first moment, as the guard does
            self.starts_at = day_start(self.effective_from, _CENTER_TZ)
        super().save(*args, **kwargs)


@track_history()
class PriceItem(models.Model):
    version = models.ForeignKey(PriceListVersion, on_delete=models.CASCADE, related_name="items")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="price_items")
    unit_price = money_field()

    class Meta:
        verbose_name = "price item"
        ordering: ClassVar[list[str]] = ["version", "service"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["version", "service"], name="catalog_priceitem_unique"),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="catalog_priceitem_price_non_negative"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["service", "version"], name="catalog_priceitem_service_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            pgtrigger.Trigger(
                name="item_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Update | pgtrigger.Delete,
                func=_ITEM_GUARD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.service_id} @ {self.unit_price}"


# --- Payers and coverage -------------------------------------------------------------------


class PayerKind(models.TextChoices):
    INSURANCE = "insurance", "Insurance company"
    COMPANY = "company", "Employer or company"
    GOVERNMENT = "government", "Government scheme"
    NGO = "ngo", "NGO or charity"
    OTHER = "other", "Other"


class ClaimPeriod(models.TextChoices):
    WEEKLY = "weekly", "Weekly"
    BIWEEKLY = "biweekly", "Every two weeks"
    MONTHLY = "monthly", "Monthly"
    QUARTERLY = "quarterly", "Quarterly"


@track_history()
class Payer(models.Model):
    """Insurance company or other third party that pays part of a bill (FEATURES 11.1).

    The payer share of a line is a receivable (AR_PAYER) until a payer payment is recorded
    (invariant 7).
    """

    code = models.CharField(max_length=30, unique=True)
    name_ar = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=PayerKind.choices, default=PayerKind.INSURANCE)
    price_list = models.ForeignKey(
        PriceList,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payers",
        help_text="Contract price list; the default cash list when empty.",
    )
    contract_no = models.CharField(max_length=100, blank=True)
    contract_start = models.DateField(null=True, blank=True)
    contract_end = models.DateField(null=True, blank=True)
    claim_period = models.CharField(
        max_length=20, choices=ClaimPeriod.choices, default=ClaimPeriod.MONTHLY
    )
    requires_card_number = models.BooleanField(default=True)
    contact_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    #: Its name appears among the accepted insurers on the public website (ADR 0029 H).
    show_on_site = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "payer"
        ordering: ClassVar[list[str]] = ["code"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("kind", PayerKind, "catalog_payer_kind_valid"),
            choice_check("claim_period", ClaimPeriod, "catalog_payer_claim_period_valid"),
            models.CheckConstraint(
                condition=Q(contract_start__isnull=True)
                | Q(contract_end__isnull=True)
                | Q(contract_end__gte=F("contract_start")),
                name="catalog_payer_contract_dates",
            ),
        ]

    def __str__(self) -> str:
        return self.name_en or self.code


class CoverageRuleKind(models.TextChoices):
    PERCENTAGE = "percentage", "Payer pays a percentage"
    COPAY = "copay", "Patient pays a fixed copay"
    CEILING = "ceiling", "Payer pays up to a ceiling"


@track_history()
class CoverageRule(models.Model):
    """How a payer shares a line with the patient (FEATURES 5.5).

    Scope, most specific first: ``service``; else ``service_kind``; else neither (the payer's
    default rule). At most one active rule per scope.

    * ``percentage``: payer pays ``payer_percent`` of the net line.
    * ``copay``: patient pays ``copay_amount`` (capped at the line), payer the rest.
    * ``ceiling``: payer pays ``payer_percent`` (default 100) up to ``ceiling_amount``.
    """

    payer = models.ForeignKey(Payer, on_delete=models.CASCADE, related_name="coverage_rules")
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, null=True, blank=True, related_name="coverage_rules"
    )
    service_kind = models.CharField(max_length=20, choices=ServiceKind.choices, blank=True)
    rule_kind = models.CharField(max_length=20, choices=CoverageRuleKind.choices)
    payer_percent = percent_field(null=True, blank=True)
    copay_amount = money_field(null=True, blank=True)
    ceiling_amount = money_field(null=True, blank=True)
    requires_pre_approval = models.BooleanField(
        default=False, help_text="The line needs a payer pre-approval reference (FEATURES 5.8)."
    )
    active = models.BooleanField(default=True)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "coverage rule"
        ordering: ClassVar[list[str]] = ["payer", "service", "service_kind"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("rule_kind", CoverageRuleKind, "catalog_coveragerule_kind_valid"),
            models.CheckConstraint(
                condition=Q(service_kind="") | Q(service_kind__in=ServiceKind.values),
                name="catalog_coveragerule_service_kind_valid",
            ),
            models.CheckConstraint(
                condition=Q(service__isnull=True) | Q(service_kind=""),
                name="catalog_coveragerule_one_scope",
            ),
            models.CheckConstraint(
                condition=Q(payer_percent__isnull=True)
                | (Q(payer_percent__gte=0) & Q(payer_percent__lte=100)),
                name="catalog_coveragerule_percent_range",
            ),
            models.CheckConstraint(
                condition=(Q(copay_amount__isnull=True) | Q(copay_amount__gte=0))
                & (Q(ceiling_amount__isnull=True) | Q(ceiling_amount__gte=0)),
                name="catalog_coveragerule_amounts_non_negative",
            ),
            models.CheckConstraint(
                condition=~Q(rule_kind=CoverageRuleKind.PERCENTAGE)
                | Q(payer_percent__isnull=False),
                name="catalog_coveragerule_percentage_needs_percent",
            ),
            models.CheckConstraint(
                condition=~Q(rule_kind=CoverageRuleKind.COPAY) | Q(copay_amount__isnull=False),
                name="catalog_coveragerule_copay_needs_amount",
            ),
            models.CheckConstraint(
                condition=~Q(rule_kind=CoverageRuleKind.CEILING) | Q(ceiling_amount__isnull=False),
                name="catalog_coveragerule_ceiling_needs_amount",
            ),
            models.UniqueConstraint(
                fields=["payer", "service"],
                condition=Q(active=True, service__isnull=False),
                name="catalog_coveragerule_one_per_service",
            ),
            models.UniqueConstraint(
                fields=["payer", "service_kind"],
                condition=Q(active=True, service__isnull=True) & ~Q(service_kind=""),
                name="catalog_coveragerule_one_per_kind",
            ),
            models.UniqueConstraint(
                fields=["payer"],
                condition=Q(active=True, service__isnull=True, service_kind=""),
                name="catalog_coveragerule_one_default",
            ),
        ]

    def __str__(self) -> str:
        scope = self.service_id or self.service_kind or "default"
        return f"{self.payer_id}/{scope}: {self.rule_kind}"


@track_history()
class Exclusion(models.Model):
    """A service (or a whole kind) the payer never covers: 100% to the patient (FEATURES 5.7)."""

    payer = models.ForeignKey(Payer, on_delete=models.CASCADE, related_name="exclusions")
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, null=True, blank=True, related_name="exclusions"
    )
    service_kind = models.CharField(max_length=20, choices=ServiceKind.choices, blank=True)
    note = models.CharField(max_length=300, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "coverage exclusion"
        ordering: ClassVar[list[str]] = ["payer", "service", "service_kind"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(service_kind="") | Q(service_kind__in=ServiceKind.values),
                name="catalog_exclusion_service_kind_valid",
            ),
            models.CheckConstraint(
                condition=(Q(service__isnull=False) & Q(service_kind=""))
                | (Q(service__isnull=True) & ~Q(service_kind="")),
                name="catalog_exclusion_exactly_one_scope",
            ),
            models.UniqueConstraint(
                fields=["payer", "service"],
                condition=Q(service__isnull=False),
                name="catalog_exclusion_unique_service",
            ),
            models.UniqueConstraint(
                fields=["payer", "service_kind"],
                condition=Q(service__isnull=True),
                name="catalog_exclusion_unique_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.payer_id} excludes {self.service_id or self.service_kind}"
