"""Doctor fee share: rules, who performed, and the monthly statements (FEATURES 5.14, ADR 0035).

Database backstops (the domain and services check first):

* ``ShareRule``: two rules of one reach never share a day (exclusion constraints). A rule's
  terms never change; it may only be given a last day, today or later, and is deleted only
  before it starts (``rule_guard``). No rule starts inside a month already approved.
* ``DoctorStatement``: one per doctor and month, at most one draft per doctor. An approved
  statement never changes; its approver is never the doctor concerned; it is approved only
  after its month; its totals equal its lines and it carries the negative balance of the
  doctor's previous approved statement (deferred trigger).
* ``StatementLine``: frozen with its statement. What a service line earned is on one statement
  only (unique ``(service_line, sequence)`` over frozen lines: 1 is the earning, later numbers
  are changes linked to it), and each line continues from what the frozen ones already gave,
  so two approvals at once can never give a share twice.
* ``PerformedBy``: the documented answer to "which doctor performed this?" for lines whose
  records do not say; fixed once the line is on an approved statement.
"""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

import pgtrigger
from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import RangeOperators
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce

from apps.core.db import (
    CENTER_TIME_ZONE,
    ZERO,
    CenterDate,
    DayRange,
    choice_check,
    money_field,
    parent_must_be_editable,
    percent_field,
    protect_when,
    track_history,
    truncate_guard,
)

#: The center's day, in trigger SQL.
_TODAY = f"(now() AT TIME ZONE '{CENTER_TIME_ZONE}')::date"


class ShareKind(models.TextChoices):
    """The service kinds a doctor performs (``domain.doctor_share.SHARE_KINDS``)."""

    CONSULTATION = "consultation", "Consultation"
    LAB = "lab", "Laboratory test"
    PROCEDURE = "procedure", "Procedure"


class ShareMethod(models.TextChoices):
    PERCENT = "percent", "Percent of the money"
    FIXED = "fixed", "Fixed amount per unit"


class ShareBasis(models.TextChoices):
    BILLED = "billed", "On what was billed"
    COLLECTED = "collected", "On what was collected"


def _no_overlap(name: str, scope: str, condition: Q) -> ExclusionConstraint:
    return ExclusionConstraint(
        name=name,
        expressions=[
            (Coalesce("doctor", Value(0)), RangeOperators.EQUAL),
            (scope, RangeOperators.EQUAL),
            (DayRange(F("starts_on"), F("ends_on")), RangeOperators.OVERLAPS),
        ],
        condition=condition,
    )


_RULE_GUARD_SQL = f"""
    IF TG_OP = 'DELETE' THEN
        IF OLD.starts_on <= {_TODAY} THEN
            RAISE EXCEPTION 'SHARE_RULE_STARTED: rule % has started', OLD.id;
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF EXISTS (
            SELECT 1 FROM doctor_shares_doctorstatement s
             WHERE s.status = 'approved' AND s.period_end >= NEW.starts_on
               AND (NEW.doctor_id IS NULL OR s.doctor_id = NEW.doctor_id)
        ) THEN
            RAISE EXCEPTION 'SHARE_RULE_PERIOD_CLOSED: a statement after % is approved',
                NEW.starts_on;
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.doctor_id IS DISTINCT FROM OLD.doctor_id
       OR NEW.service_id IS DISTINCT FROM OLD.service_id
       OR NEW.service_kind IS DISTINCT FROM OLD.service_kind
       OR NEW.method IS DISTINCT FROM OLD.method
       OR NEW.percent IS DISTINCT FROM OLD.percent
       OR NEW.amount IS DISTINCT FROM OLD.amount
       OR NEW.basis IS DISTINCT FROM OLD.basis
       OR NEW.starts_on IS DISTINCT FROM OLD.starts_on THEN
        RAISE EXCEPTION 'SHARE_RULE_FIXED: the terms of rule % never change', OLD.id;
    END IF;
    IF NEW.ends_on IS DISTINCT FROM OLD.ends_on
       AND (OLD.ends_on < {_TODAY} OR NEW.ends_on < {_TODAY}) THEN
        RAISE EXCEPTION 'SHARE_RULE_FIXED: the past days of rule % never change', OLD.id;
    END IF;
    RETURN NEW;
"""  # noqa: S608 - constants only


@track_history()
class ShareRule(models.Model):
    """What the performing doctor earns, from ``starts_on`` through ``ends_on``.

    Precedence on one line: ``doctor`` set before empty (all doctors), then ``service`` set
    before empty (every service of ``service_kind``).
    """

    doctor = models.ForeignKey(
        "core.DoctorProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="share_rules",
        help_text="Empty = every doctor.",
    )
    service_kind = models.CharField(
        max_length=20, choices=ShareKind.choices, help_text="The kind of ``service`` when set."
    )
    service = models.ForeignKey(
        "catalog.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="share_rules",
        help_text="Empty = every service of the kind.",
    )
    method = models.CharField(max_length=10, choices=ShareMethod.choices)
    percent = percent_field(null=True, blank=True)
    amount = money_field(null=True, blank=True, help_text="Per unit, for a fixed share.")
    basis = models.CharField(max_length=10, choices=ShareBasis.choices)
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True, help_text="Last day covered.")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "doctor share rule"
        ordering: ClassVar[list[str]] = ["-starts_on", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("service_kind", ShareKind, "doctor_shares_rule_kind_valid"),
            choice_check("basis", ShareBasis, "doctor_shares_rule_basis_valid"),
            models.CheckConstraint(
                condition=Q(
                    method=ShareMethod.PERCENT,
                    percent__isnull=False,
                    percent__gte=0,
                    percent__lte=100,
                    amount__isnull=True,
                )
                | Q(
                    method=ShareMethod.FIXED,
                    amount__isnull=False,
                    amount__gte=0,
                    percent__isnull=True,
                ),
                name="doctor_shares_rule_terms_complete",
            ),
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True) | Q(ends_on__gte=F("starts_on")),
                name="doctor_shares_rule_days_in_order",
            ),
            _no_overlap(
                "doctor_shares_rule_service_no_overlap", "service", Q(service__isnull=False)
            ),
            _no_overlap(
                "doctor_shares_rule_kind_no_overlap", "service_kind", Q(service__isnull=True)
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            pgtrigger.Trigger(
                name="rule_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Insert | pgtrigger.Update | pgtrigger.Delete,
                func=_RULE_GUARD_SQL,
            ),
        ]

    def __str__(self) -> str:
        return f"rule {self.pk} from {self.starts_on}"


@track_history()
class PerformedBy(models.Model):
    """Who performed a line whose own records name no doctor (a nurse pressed "done").

    A person says so and is recorded; ``doctor`` empty means "no doctor performed it", which
    takes the line off the list of unassigned work.
    """

    service_line = models.OneToOneField(
        "orders.ServiceLine", on_delete=models.PROTECT, related_name="share_performer"
    )
    doctor = models.ForeignKey(
        "core.DoctorProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    note = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField()

    class Meta:
        verbose_name = "performing doctor of a line"
        verbose_name_plural = "performing doctors of lines"
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            pgtrigger.Trigger(
                name="performer_guard",
                when=pgtrigger.Before,
                operation=pgtrigger.Update | pgtrigger.Delete,
                func="""
                    IF EXISTS (SELECT 1 FROM doctor_shares_statementline l
                                WHERE l.service_line_id = OLD.service_line_id AND l.frozen) THEN
                        RAISE EXCEPTION
                            'SHARE_LINE_STATED: line % is on an approved statement',
                            OLD.service_line_id;
                    END IF;
                    IF TG_OP = 'DELETE' THEN
                        RETURN OLD;
                    END IF;
                    RETURN NEW;
                """,
            ),
        ]

    def __str__(self) -> str:
        return f"line {self.service_line_id}: doctor {self.doctor_id}"


class StatementStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    APPROVED = "approved", "Approved"


#: Commit-time check of an approved statement against its lines, the doctor's earlier statements
#: and its approver.
_STATEMENT_CONSISTENT_SQL = """
    SELECT count(*), count(*) FILTER (WHERE NOT frozen), coalesce(sum(share), 0)
      INTO n_lines, n_unfrozen, s_share
      FROM doctor_shares_statementline WHERE statement_id = NEW.id;
    IF n_lines = 0 THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_EMPTY: statement % has no lines', NEW.id;
    END IF;
    IF n_unfrozen > 0 OR n_lines <> NEW.line_count OR s_share <> NEW.lines_total THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: totals of % differ from its lines', NEW.id;
    END IF;
    IF EXISTS (SELECT 1 FROM core_doctorprofile d
                WHERE d.id = NEW.doctor_id AND d.user_id = NEW.approved_by_id) THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_SELF_APPROVAL: % is the approver''s own', NEW.id;
    END IF;
    -- It follows the doctor's approved statement before it and carries its negative balance. (An
    -- earlier month cannot slip in behind a later one: ``previous`` is unique, and only one
    -- statement of a doctor has none.)
    SELECT s.id, s.net INTO last_id, last_net
      FROM doctor_shares_doctorstatement s
     WHERE s.doctor_id = NEW.doctor_id AND s.status = 'approved'
       AND s.period_start < NEW.period_start
     ORDER BY s.period_start DESC LIMIT 1;
    IF last_id IS DISTINCT FROM NEW.previous_id
       OR NEW.carried_in <> least(coalesce(last_net, 0), 0) THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: % does not follow the last one', NEW.id;
    END IF;
    -- Each line continues from what approved statements already gave for its service line.
    IF EXISTS (
        SELECT 1 FROM doctor_shares_statementline l
         WHERE l.statement_id = NEW.id
           AND (l.share_before <> coalesce((
                    SELECT sum(p.share) FROM doctor_shares_statementline p
                     WHERE p.service_line_id = l.service_line_id AND p.frozen
                       AND p.sequence < l.sequence), 0)
                OR (l.sequence > 1 AND NOT EXISTS (
                    SELECT 1 FROM doctor_shares_statementline o
                      JOIN doctor_shares_doctorstatement os ON os.id = o.statement_id
                     WHERE o.id = l.original_id AND o.service_line_id = l.service_line_id
                       AND o.sequence = 1 AND o.frozen AND os.doctor_id = NEW.doctor_id)))
    ) THEN
        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: a line of % does not continue its share',
            NEW.id;
    END IF;
    RETURN NULL;
"""


@track_history()
class DoctorStatement(models.Model):
    """What a doctor earned in a month (FEATURES 12.12).

    ``net`` = ``lines_total`` + ``carried_in``. Above zero it is owed to the doctor
    (``amount_due``); below zero the doctor's next statement carries it in.
    """

    number = models.CharField(
        max_length=30, unique=True, null=True, blank=True, help_text="Assigned at approval."
    )
    doctor = models.ForeignKey(
        "core.DoctorProfile", on_delete=models.PROTECT, related_name="share_statements"
    )
    period_start = models.DateField(help_text="First day of the month.")
    period_end = models.DateField(help_text="Last day of the month.")
    status = models.CharField(
        max_length=10, choices=StatementStatus.choices, default=StatementStatus.DRAFT
    )
    previous = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="following",
        help_text="The doctor's approved statement before this one.",
    )
    line_count = models.PositiveIntegerField(default=0)
    waiting_count = models.PositiveIntegerField(
        default=0, help_text="Lines on a collected basis whose money had not all come in."
    )
    lines_total = money_field(default=ZERO, help_text="Sum of the lines; may be negative.")
    carried_in = money_field(default=ZERO, help_text="Zero or negative, from ``previous``.")
    net = money_field(default=ZERO)
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    prepared_at = models.DateTimeField()
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "doctor statement"
        ordering: ClassVar[list[str]] = ["-period_start", "doctor"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            choice_check("status", StatementStatus, "doctor_shares_statement_status_valid"),
            models.UniqueConstraint(
                fields=["doctor", "period_start"], name="doctor_shares_statement_once_a_month"
            ),
            models.UniqueConstraint(
                fields=["doctor"],
                condition=Q(status=StatementStatus.DRAFT),
                name="doctor_shares_statement_one_draft",
            ),
            models.UniqueConstraint(
                fields=["doctor"],
                condition=Q(status=StatementStatus.APPROVED, previous__isnull=True),
                name="doctor_shares_statement_one_first",
            ),
            models.CheckConstraint(
                condition=Q(period_start__day=1) & Q(period_end__gt=F("period_start")),
                name="doctor_shares_statement_is_a_month",
            ),
            models.CheckConstraint(
                condition=Q(carried_in__lte=0) & Q(net=F("lines_total") + F("carried_in")),
                name="doctor_shares_statement_net_adds_up",
            ),
            models.CheckConstraint(
                condition=Q(status=StatementStatus.DRAFT)
                | Q(
                    number__isnull=False,
                    approved_by__isnull=False,
                    approved_at__isnull=False,
                    line_count__gt=0,
                ),
                name="doctor_shares_statement_approval_documented",
            ),
            models.CheckConstraint(
                condition=Q(approved_at__isnull=True) | Q(period_end__lt=CenterDate("approved_at")),
                name="doctor_shares_statement_after_its_month",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["period_start", "status"], name="doctor_shares_period_idx"),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            protect_when(
                "statement_frozen",
                code="DOCTOR_STATEMENT_FROZEN",
                message="approved doctor statements never change",
                condition=pgtrigger.Q(old__status="approved"),
            ),
            pgtrigger.Trigger(
                name="statement_consistent",
                when=pgtrigger.After,
                operation=pgtrigger.Insert | pgtrigger.Update,
                timing=pgtrigger.Deferred,
                condition=pgtrigger.Q(new__status="approved"),
                declare=[
                    ("n_lines", "integer"),
                    ("n_unfrozen", "integer"),
                    ("s_share", "numeric"),
                    ("last_id", "bigint"),
                    ("last_net", "numeric"),
                ],
                func=_STATEMENT_CONSISTENT_SQL,
            ),
        ]

    def __str__(self) -> str:
        return self.number or f"draft statement {self.pk}"

    @property
    def amount_due(self) -> Decimal:
        """What the center owes on this statement once it is approved: ``net``, or nothing when
        it is negative (the next statement carries that in)."""
        return max(self.net, ZERO)


class StatementLine(models.Model):
    """What one service line gave the doctor on one statement: ``share`` is its running total
    (``share_total``) less what earlier statements gave (``share_before``)."""

    statement = models.ForeignKey(DoctorStatement, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveIntegerField()
    service_line = models.ForeignKey(
        "orders.ServiceLine", on_delete=models.PROTECT, related_name="share_lines"
    )
    invoice_line = models.ForeignKey(
        "billing.InvoiceLine", on_delete=models.PROTECT, related_name="+"
    )
    rule = models.ForeignKey(ShareRule, on_delete=models.PROTECT, related_name="lines")
    sequence = models.PositiveSmallIntegerField(
        help_text="1: the earning. Later: a change of it, linked by ``original``."
    )
    original = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="changes"
    )
    units = models.PositiveIntegerField(help_text="Billed units, less credited ones.")
    net_amount = money_field(help_text="Billed, less discount and credit notes.")
    base_amount = money_field(help_text="The part of it the share is taken from.")
    share_total = money_field(help_text="Everything the line has earned so far.")
    share_before = money_field(help_text="What approved statements already gave.")
    share = money_field(help_text="This statement's part; negative when money was taken back.")
    frozen = models.BooleanField(default=False)

    class Meta:
        verbose_name = "doctor statement line"
        ordering: ClassVar[list[str]] = ["statement", "line_no"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["statement", "line_no"], name="doctor_shares_line_no_unique"
            ),
            models.UniqueConstraint(
                fields=["statement", "service_line"], name="doctor_shares_line_once_per_statement"
            ),
            # A share is given once, whoever approves what at the same time.
            models.UniqueConstraint(
                fields=["service_line", "sequence"],
                condition=Q(frozen=True),
                name="doctor_shares_line_given_once",
            ),
            models.CheckConstraint(
                condition=Q(sequence=1, original__isnull=True, share_before=0)
                | Q(sequence__gt=1, original__isnull=False),
                name="doctor_shares_line_change_has_original",
            ),
            models.CheckConstraint(
                condition=Q(share=F("share_total") - F("share_before")) & ~Q(share=0),
                name="doctor_shares_line_share_is_the_change",
            ),
            models.CheckConstraint(
                condition=Q(share_total__gte=0)
                & Q(share_total__lte=F("base_amount"))
                & Q(base_amount__lte=F("net_amount"))
                & Q(share_before__gte=0),
                name="doctor_shares_line_within_the_money",
            ),
        ]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            truncate_guard(),
            protect_when(
                "line_frozen",
                code="DOCTOR_STATEMENT_FROZEN",
                message="lines of approved doctor statements never change",
                condition=pgtrigger.Q(old__frozen=True),
            ),
            parent_must_be_editable(
                "line_needs_draft_statement",
                code="DOCTOR_STATEMENT_FROZEN",
                parent_table="doctor_shares_doctorstatement",
                fk_column="statement_id",
                editable_condition="p.status = 'draft'",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.statement_id}#{self.line_no}"
