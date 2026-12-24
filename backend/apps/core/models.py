"""Core models: users, roles and the permission matrix, center settings, numbering,
reason codes, departments, rooms, doctor profiles, notifications and the login audit.

Every mutable configuration model is tracked by django-pghistory (insert, update, delete
snapshots linked to the request context set by ``api.middleware``).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar, Self

import pghistory
import pgtrigger
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.db import money_field
from apps.core.roles import ROLE_CODES
from domain import public_site as public_site_rules
from domain.errors import DomainError
from domain.lockout import LockState, is_locked
from domain.pricing import MAX_INCREASE_PERCENT
from domain.throttle import WindowState


def _full_history() -> list[pghistory.RowEvent]:
    return [pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent()]


class Language(models.TextChoices):
    AR = "ar", "العربية"
    EN = "en", "English"


class Theme(models.TextChoices):
    LIGHT = "light", "Light"
    DARK = "dark", "Dark"
    WARM = "warm", "Warm"


class DigitStyle(models.TextChoices):
    LATIN = "latin", "Latin (0123)"
    ARABIC = "arabic", "Arabic-Indic (٠١٢٣)"


# --- Roles and users --------------------------------------------------------------------


@pghistory.track(*_full_history())
class Role(models.Model):
    code = models.CharField(max_length=40, unique=True)
    name_ar = models.CharField(max_length=100)
    name_en = models.CharField(max_length=100)

    class Meta:
        ordering: ClassVar[list[str]] = ["code"]

    def __str__(self) -> str:
        return self.name_en or self.code

    def clean(self) -> None:
        if self.code not in ROLE_CODES:
            raise ValidationError({"code": f"Unknown role code {self.code!r}"})


@pghistory.track(
    pghistory.InsertEvent(),
    pghistory.UpdateEvent(),
    exclude=["password", "last_login", "failed_login_count", "locked_until"],
)
class User(AbstractUser):
    full_name_ar = models.CharField(max_length=150, blank=True)
    full_name_en = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    # "" = the user never chose (MeOut sends null): the client keeps the device's choice
    # (pre-login pick, then prefers-color-scheme) and saves it at first login (ARCHITECTURE 5.1).
    language = models.CharField(max_length=2, choices=Language.choices, blank=True, default="")
    theme = models.CharField(max_length=10, choices=Theme.choices, blank=True, default="")
    must_change_password = models.BooleanField(
        default=True, help_text="Forces a password change at next login (FEATURES 0.1)."
    )
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    # Audited proxy for password changes: the hash itself is never copied into history.
    password_changed_at = models.DateTimeField(null=True, blank=True, editable=False)
    roles: models.ManyToManyField[Role, UserRole] = models.ManyToManyField(
        Role, through="UserRole", related_name="users", blank=True
    )

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        ordering: ClassVar[list[str]] = ["username"]

    def __str__(self) -> str:
        return self.username

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self._state.adding and self.password_changed_at is None and self.password:
            self.password_changed_at = timezone.now()
        super().save(*args, **kwargs)

    def set_password(self, raw_password: str | None) -> None:
        super().set_password(raw_password)
        self.password_changed_at = timezone.now()

    @property
    def display_name_ar(self) -> str:
        return self.full_name_ar or self.full_name_en or self.username

    @property
    def display_name_en(self) -> str:
        return self.full_name_en or self.full_name_ar or self.username

    @property
    def lock_state(self) -> LockState:
        return LockState(failed_count=self.failed_login_count, locked_until=self.locked_until)

    def is_locked(self, now: datetime | None = None) -> bool:
        return is_locked(self.lock_state, now or timezone.now())

    def role_codes(self) -> list[str]:
        return sorted(self.roles.values_list("code", flat=True))


@pghistory.track(pghistory.InsertEvent(), pghistory.DeleteEvent())
class UserRole(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_roles")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="role_users")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["user", "role"], name="core_userrole_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.role_id}"


@pghistory.track(*_full_history())
class RolePermission(models.Model):
    """Override of a permission code's default for one role (the editable matrix)."""

    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="permission_overrides")
    code = models.CharField(max_length=100)
    allowed = models.BooleanField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["role__code", "code"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["role", "code"], name="core_rolepermission_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.role_id}:{self.code}={'allow' if self.allowed else 'deny'}"

    def clean(self) -> None:
        from apps.core.permissions import is_registered

        if not is_registered(self.code):
            raise ValidationError({"code": f"Unknown permission code {self.code!r}"})


# --- Singletons ------------------------------------------------------------------------


class SingletonModel(models.Model):
    """A table that always holds exactly one row with primary key 1."""

    SINGLETON_PK: ClassVar[int] = 1

    class Meta:
        abstract = True
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=models.Q(id=1), name="%(app_label)s_%(class)s_single"),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.pk = self.SINGLETON_PK
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise DomainError("SINGLETON_NOT_DELETABLE", f"{type(self).__name__} cannot be deleted")

    @classmethod
    def load(cls) -> Self:
        obj, _ = cls._default_manager.get_or_create(pk=cls.SINGLETON_PK)
        return obj


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent())
class CenterProfile(SingletonModel):
    """Identity of the medical center, printed on documents (FEATURES 13.1)."""

    name_ar = models.CharField(max_length=200, blank=True)
    name_en = models.CharField(max_length=200, blank=True)
    address = models.CharField(max_length=300, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    logo = models.FileField(upload_to="center/", blank=True)
    registration_no = models.CharField(max_length=100, blank=True)
    tax_no = models.CharField(max_length=100, blank=True)
    digits = models.CharField(max_length=10, choices=DigitStyle.choices, default=DigitStyle.LATIN)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(SingletonModel.Meta):
        verbose_name = "center profile"

    def __str__(self) -> str:
        return self.name_en or self.name_ar or "Center profile"


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent())
class CenterPage(SingletonModel):
    """The fixed sections of the public center page in the patient portal (not a CMS).

    Identity (name, logo), address and the main phone come from :class:`CenterProfile`;
    departments and doctors with their clinic days are read from ``Department``,
    ``DoctorProfile`` and the doctors' weekly schedules. This row holds only what has no
    other home: a short text, opening hours (``domain.center_page``), extra contact
    channels, directions, which sections show, and which departments or doctors are kept
    off the page. Never prices.
    """

    about_ar = models.TextField(max_length=600, blank=True)
    about_en = models.TextField(max_length=600, blank=True)
    #: Seven ``{weekday, closed, opens, closes}`` rows (``domain.center_page.parse_hours``),
    #: or empty while the center has not published its hours.
    hours = models.JSONField(default=list, blank=True)
    #: International digits for a wa.me link (``domain.center_page.whatsapp_number``).
    whatsapp = models.CharField(max_length=20, blank=True)
    email = models.EmailField(max_length=120, blank=True)
    directions_ar = models.TextField(max_length=400, blank=True)
    directions_en = models.TextField(max_length=400, blank=True)
    show_about = models.BooleanField(default=True)
    show_hours = models.BooleanField(default=True)
    show_departments = models.BooleanField(default=True)
    show_doctors = models.BooleanField(default=True)
    show_announcements = models.BooleanField(default=True)
    show_contact = models.BooleanField(default=True)
    show_address = models.BooleanField(default=True)
    hidden_department_ids = models.JSONField(default=list, blank=True)
    hidden_doctor_ids = models.JSONField(default=list, blank=True)
    # --- Website content (ADR 0029 H, Phase 2). Rules: ``domain.center_content``. ---
    hero_title_ar = models.CharField(max_length=120, blank=True)
    hero_title_en = models.CharField(max_length=120, blank=True)
    hero_text_ar = models.TextField(max_length=300, blank=True)
    hero_text_en = models.TextField(max_length=300, blank=True)
    #: At most 20 ``{name_ar, name_en}`` rows (``domain.center_content.FACILITY_ROW``).
    facilities = models.JSONField(default=list, blank=True)
    #: At most 8 ``{title_ar, title_en, text_ar, text_en}`` rows ("why us").
    reasons = models.JSONField(default=list, blank=True)
    accessibility_ar = models.TextField(max_length=600, blank=True)
    accessibility_en = models.TextField(max_length=600, blank=True)
    privacy_ar = models.TextField(max_length=2000, blank=True)
    privacy_en = models.TextField(max_length=2000, blank=True)
    cancellation_policy_ar = models.TextField(max_length=1000, blank=True)
    cancellation_policy_en = models.TextField(max_length=1000, blank=True)
    #: A plain https link the visitor's phone opens (never embedded or fetched).
    maps_url = models.CharField(max_length=500, blank=True)
    show_services = models.BooleanField(default=True)
    show_insurance = models.BooleanField(default=True)
    show_faq = models.BooleanField(default=True)
    show_testimonials = models.BooleanField(default=True)
    show_facilities = models.BooleanField(default=True)
    show_policies = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(SingletonModel.Meta):
        verbose_name = "center page"

    def __str__(self) -> str:
        return "Center page"


def _rule(name: str, help_text: str) -> models.PositiveIntegerField[int, int]:
    low, high = public_site_rules.RULE_RANGES[name]
    return models.PositiveIntegerField(
        default=public_site_rules.RULE_DEFAULTS[name],
        validators=[MinValueValidator(low), MaxValueValidator(high)],
        help_text=help_text,
    )


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent())
class PublicSiteSettings(SingletonModel):
    """What the public reaches, and the online booking rules (ADR 0028, 0029).

    Three switches, all off on a new install: the center website, online booking, and patient
    sign-in with tracking. The service layer enforces them (``apps.core.services.require_*``).
    The booking rules were environment settings before (``PORTAL_BOOKING_*``); the creating
    migration copied their values. Ranges and defaults: ``domain.public_site``. Every save
    carries a reason in the history (``update_public_site_settings``).
    """

    site_enabled = models.BooleanField(default=False)
    online_booking_enabled = models.BooleanField(default=False)
    patient_tracking_enabled = models.BooleanField(default=False)

    lead_minutes = _rule("lead_minutes", "Earliest online booking after now, in minutes.")
    horizon_days = _rule("horizon_days", "Last day a patient can book online, from today.")
    max_open = _rule("max_open", "Future online bookings one person may hold.")
    cancel_cutoff_hours = _rule(
        "cancel_cutoff_hours", "A booking is cancelled online at least this long before it."
    )
    reschedule_allowed = models.BooleanField(default=True)
    reschedule_cutoff_hours = _rule("reschedule_cutoff_hours", "Same family as the cancel cut-off.")
    require_approval = models.BooleanField(
        default=True, help_text="Online bookings wait for reception's approval (ADR 0029 A2)."
    )
    request_ttl_hours = _rule("request_ttl_hours", "An unanswered request expires after this.")
    guest_booking_enabled = models.BooleanField(default=True)
    max_guest_bookings_per_phone = _rule(
        "max_guest_bookings_per_phone", "Open guest bookings per phone number."
    )
    max_pending_per_doctor_day = _rule(
        "max_pending_per_doctor_day", "Requests waiting for approval per doctor per day."
    )
    max_requests_per_address_day = _rule(
        "max_requests_per_address_day", "Online requests per client address per day."
    )
    pow_difficulty_bits = _rule("pow_difficulty_bits", "Proof-of-work leading zero bits.")
    guest_retention_days = _rule(
        "guest_retention_days", "Unlinked ended guest bookings are anonymized after this."
    )
    min_review_minutes = _rule(
        "min_review_minutes", "Shortest time reception has to answer a request."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(SingletonModel.Meta):
        verbose_name = "public site settings"
        verbose_name_plural = "public site settings"

    def __str__(self) -> str:
        return "Public site settings"


@pghistory.track(*_full_history())
class Announcement(models.Model):
    """A notice on the public center page, shown while active and inside its dates."""

    title_ar = models.CharField(max_length=120, blank=True)
    title_en = models.CharField(max_length=120, blank=True)
    body_ar = models.TextField(max_length=600, blank=True)
    body_en = models.TextField(max_length=600, blank=True)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["sort_order", "-starts_on", "-id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(starts_on__isnull=True)
                | Q(ends_on__isnull=True)
                | Q(ends_on__gte=F("starts_on")),
                name="core_announcement_dates_ordered",
            ),
            models.CheckConstraint(
                condition=~Q(title_ar="") | ~Q(title_en=""),
                name="core_announcement_has_title",
            ),
        ]

    def __str__(self) -> str:
        return self.title_en or self.title_ar


class CenterMediaKind(models.TextChoices):
    HERO = "hero", "Hero image"
    GALLERY = "gallery", "Gallery image"
    DOCTOR = "doctor", "Doctor photo"


@pghistory.track(*_full_history())
class CenterMedia(models.Model):
    """An image of the public website, uploaded by staff (ADR 0029 H): PNG, JPEG or WebP, at most
    2 MB, checked by its bytes (``domain.images``). Served by
    ``GET /api/portal/center-media/{id}?v=``; the website never links an external image."""

    kind = models.CharField(max_length=10, choices=CenterMediaKind.choices)
    file = models.FileField(upload_to="center/media/")
    content_type = models.CharField(max_length=20)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    size_bytes = models.PositiveIntegerField()
    alt_ar = models.CharField(max_length=200, blank=True)
    alt_en = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "center media"
        verbose_name_plural = "center media"
        ordering: ClassVar[list[str]] = ["kind", "sort_order", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(kind__in=CenterMediaKind.values), name="core_centermedia_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(size_bytes__lte=2 * 1024 * 1024), name="core_centermedia_max_2mb"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} #{self.pk}"


@pghistory.track(*_full_history())
class CenterFaq(models.Model):
    """A question and its answer on the public website (bilingual, ordered, can be hidden)."""

    question_ar = models.CharField(max_length=200, blank=True)
    question_en = models.CharField(max_length=200, blank=True)
    answer_ar = models.TextField(max_length=1000, blank=True)
    answer_en = models.TextField(max_length=1000, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "center FAQ entry"
        ordering: ClassVar[list[str]] = ["sort_order", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~Q(question_ar="") | ~Q(question_en=""),
                name="core_centerfaq_has_question",
            ),
            models.CheckConstraint(
                condition=~Q(answer_ar="") | ~Q(answer_en=""), name="core_centerfaq_has_answer"
            ),
        ]

    def __str__(self) -> str:
        return self.question_en or self.question_ar


@pghistory.track(*_full_history())
class Testimonial(models.Model):
    """What a patient said, entered by staff and shown only once approved (ADR 0029 A6).

    The public never submits one. Approval needs ``core.approve_testimonial``; editing the text
    or the author takes the approval back (``domain.center_content``).
    """

    text_ar = models.TextField(max_length=400, blank=True)
    text_en = models.TextField(max_length=400, blank=True)
    author_ar = models.CharField(max_length=80, blank=True)
    author_en = models.CharField(max_length=80, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)
    approved_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["sort_order", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~Q(text_ar="") | ~Q(text_en=""), name="core_testimonial_has_text"
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True, approved_at__isnull=True)
                | Q(approved_by__isnull=False, approved_at__isnull=False),
                name="core_testimonial_approval_documented",
            ),
        ]

    def __str__(self) -> str:
        return (self.text_en or self.text_ar)[:40]


class PrintDocument(models.TextChoices):
    INVOICE = "invoice", "Invoice"
    RECEIPT = "receipt", "Receipt"
    PRESCRIPTION = "prescription", "Prescription"
    REFERRAL = "referral", "Referral letter"
    LAB_RESULT = "lab_result", "Lab result"
    CLAIM_EXPORT = "claim_export", "Claim export"
    SHIFT_REPORT = "shift_report", "Shift report"


class PaperSize(models.TextChoices):
    A4 = "a4", "A4"
    THERMAL_80 = "thermal_80", "Thermal 80 mm"


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent())
class PrintTemplate(models.Model):
    """Header and footer of one printed document on one paper size (FEATURES 0.10, 13.7)."""

    document = models.CharField(max_length=20, choices=PrintDocument.choices)
    paper = models.CharField(max_length=20, choices=PaperSize.choices, default=PaperSize.A4)
    show_logo = models.BooleanField(default=True)
    header_ar = models.TextField(blank=True)
    header_en = models.TextField(blank=True)
    footer_ar = models.TextField(blank=True)
    footer_en = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "print template"
        ordering: ClassVar[list[str]] = ["document", "paper"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["document", "paper"], name="core_printtemplate_one_per_paper"
            ),
            models.CheckConstraint(
                condition=models.Q(document__in=PrintDocument.values),
                name="core_printtemplate_document_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(paper__in=PaperSize.values),
                name="core_printtemplate_paper_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.document} ({self.paper})"


def _default_discount_limits() -> dict[str, int]:
    return {"cashier": 0, "cashier_supervisor": 25, "accountant": 25, "manager": 100}


def _default_perform_first_roles() -> list[str]:
    return ["cashier_supervisor", "manager"]


class PartialDispenseRemainder(models.TextChoices):
    """What happens to the undispensed rest of a partly dispensed line (FLOW 6, FEATURES 8.3)."""

    DEFER = "defer", "Keep it open to dispense later"
    REFUND = "refund", "Cancel it and refund the patient"


#: Service kinds ``Policy.confirmed_money_kinds`` may name. A bed night is not one: it is given
#: before it is billed, under the stay's own authorization (ADR 0018), so it never waits.
CONFIRMED_MONEY_KINDS: tuple[str, ...] = (
    "consultation",
    "lab",
    "procedure",
    "drug",
    "consumable",
)


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent())
class Policy(SingletonModel):
    """Center-wide policy switches (FEATURES 13.4).

    ``default_pay_first`` is documentation, not a switch: pay-first is invariant 1, and
    perform-first exists only as a documented authorization (ADR 0006). The database keeps it
    on.
    """

    allow_partial_payment = models.BooleanField(default=False)
    default_pay_first = models.BooleanField(
        default=True, help_text="Always on: perform-first needs an authorization (invariant 1)."
    )
    pending_transfer_alert_days = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(90)],
        help_text="Alert verifiers about transfers pending longer than this (FEATURES 0.13).",
    )
    partial_dispense_remainder = models.CharField(
        max_length=10,
        choices=PartialDispenseRemainder.choices,
        default=PartialDispenseRemainder.DEFER,
        help_text="Default for the undispensed rest of a line when stock runs short (FLOW 6).",
    )
    show_estimated_cost = models.BooleanField(
        default=False,
        help_text="Doctors with the permission may see an estimated cost of orders (3.8).",
    )
    follow_up_window_days = models.PositiveSmallIntegerField(default=7)
    follow_up_discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("100.00"),
        validators=[MinValueValidator(Decimal(0)), MaxValueValidator(Decimal(100))],
    )
    discount_limit_percent = models.JSONField(
        default=_default_discount_limits,
        help_text='Maximum discount percent per role code, e.g. {"cashier": 0}.',
    )
    session_idle_minutes = models.PositiveIntegerField(
        default=480, validators=[MinValueValidator(5), MaxValueValidator(24 * 60)]
    )
    perform_first_roles = models.JSONField(
        default=_default_perform_first_roles,
        help_text="Role codes allowed to authorize perform-first exceptions.",
    )
    claims_second_approver = models.BooleanField(
        default=True,
        help_text=(
            "Rebills and write-offs of payer rejections need a second person besides the "
            "recording user (FEATURES 11.5, ADR 0018)."
        ),
    )
    target_markup_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(MAX_INCREASE_PERCENT)],
        help_text=(
            "Markup over cost that drug and supply prices should reach; empty = no target, so "
            "only prices below cost are pointed out (FEATURES 5.16, ADR 0032)."
        ),
    )
    suggested_price_step = money_field(
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Suggested prices are rounded up to a multiple of this (cash notes).",
    )
    confirmed_money_kinds = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Service kinds whose lines wait until their transfer is confirmed; empty = a "
            "pending transfer is enough, as before (FEATURES 6.12, ADR 0033)."
        ),
    )
    voucher_second_approval_above = money_field(
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text=(
            "Payment vouchers above this need a second person to approve them; empty = whoever "
            "may approve vouchers may approve their own (FEATURES 6.13, ADR 0036)."
        ),
    )
    hold_release_second_person = models.BooleanField(
        default=True,
        help_text=(
            "A batch on hold is released by another person than the one who held it; switch "
            "off only where one person runs the pharmacy (FEATURES 8.17, ADR 0037)."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(SingletonModel.Meta):
        verbose_name = "policy"
        verbose_name_plural = "policy"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            *SingletonModel.Meta.constraints,
            models.CheckConstraint(
                condition=models.Q(follow_up_discount_percent__gte=0)
                & models.Q(follow_up_discount_percent__lte=100),
                name="core_policy_follow_up_discount_range",
            ),
            models.CheckConstraint(
                condition=models.Q(session_idle_minutes__gte=5)
                & models.Q(session_idle_minutes__lte=1440),
                name="core_policy_session_idle_range",
            ),
            models.CheckConstraint(
                condition=models.Q(default_pay_first=True), name="core_policy_pay_first_always"
            ),
            models.CheckConstraint(
                condition=models.Q(pending_transfer_alert_days__gte=1)
                & models.Q(pending_transfer_alert_days__lte=90),
                name="core_policy_transfer_alert_range",
            ),
            models.CheckConstraint(
                condition=models.Q(partial_dispense_remainder__in=PartialDispenseRemainder.values),
                name="core_policy_partial_dispense_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(target_markup_percent__isnull=True)
                | models.Q(
                    target_markup_percent__gt=0, target_markup_percent__lte=MAX_INCREASE_PERCENT
                ),
                name="core_policy_target_markup_range",
            ),
            models.CheckConstraint(
                condition=models.Q(suggested_price_step__gt=0),
                name="core_policy_suggested_step_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(confirmed_money_kinds__contained_by=list(CONFIRMED_MONEY_KINDS)),
                name="core_policy_confirmed_money_kinds_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(voucher_second_approval_above__isnull=True)
                | models.Q(voucher_second_approval_above__gte=0),
                name="core_policy_voucher_limit_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return "Policy"

    def clean(self) -> None:
        errors: dict[str, str] = {}
        limits = self.discount_limit_percent
        if not isinstance(limits, dict):
            errors["discount_limit_percent"] = "Must be an object of role code -> percent."
        else:
            for role, pct in limits.items():
                if role not in ROLE_CODES:
                    errors["discount_limit_percent"] = f"Unknown role code {role!r}."
                elif (
                    isinstance(pct, bool)
                    or not isinstance(pct, int | float)
                    or not (0 <= pct <= 100)
                ):
                    errors["discount_limit_percent"] = f"Percent for {role!r} must be 0-100."
        roles_ = self.perform_first_roles
        if not isinstance(roles_, list) or not all(r in ROLE_CODES for r in roles_):
            errors["perform_first_roles"] = "Must be a list of known role codes."
        kinds = self.confirmed_money_kinds
        if not isinstance(kinds, list) or not all(k in CONFIRMED_MONEY_KINDS for k in kinds):
            errors["confirmed_money_kinds"] = "Must be a list of service kinds that may wait."
        if errors:
            raise ValidationError(errors)

    def discount_limit_for(self, role_codes: list[str]) -> Decimal:
        """Highest discount percent allowed to a holder of ``role_codes``."""
        limits = (
            self.discount_limit_percent if isinstance(self.discount_limit_percent, dict) else {}
        )
        values = [Decimal(str(limits[r])) for r in role_codes if r in limits]
        return max(values, default=Decimal(0))


# --- Numbering -------------------------------------------------------------------------


class Sequence(models.Model):
    """Per-prefix, per-year document counter. Use ``apps.core.services.next_number``."""

    code = models.CharField(max_length=10)
    year = models.PositiveSmallIntegerField()
    last_value = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering: ClassVar[list[str]] = ["code", "-year"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["code", "year"], name="core_sequence_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.code}-{self.year}: {self.last_value}"


# --- Reference data --------------------------------------------------------------------


class ReasonCategory(models.TextChoices):
    """What a reason code explains. Seeded by migration ``0007_seed_reason_codes`` and
    those in ``reason_codes.LATER_SEEDS``."""

    LINE_CANCEL = "line_cancel", "Service line cancellation"
    VISIT_CANCEL = "visit_cancel", "Visit cancellation"
    DISCOUNT = "discount", "Discount or exemption"
    REFUND = "refund", "Refund"
    CREDIT_NOTE = "credit_note", "Credit note"
    STOCK_ADJUST = "stock_adjust", "Stock adjustment"
    VARIANCE = "variance", "Shift cash variance"
    OVERRIDE = "override", "Supervisor override"
    WRITEOFF = "writeoff", "Payer rejection: rebill or write off"
    PERFORM_FIRST = "perform_first", "Perform-first authorization"
    TRANSFER_REJECT = "transfer_reject", "Bank transfer rejection"
    RESULT_AMEND = "result_amend", "Lab result amendment"
    SAMPLE_REJECT = "sample_reject", "Lab sample rejection"
    PATIENT_MERGE = "patient_merge", "Patient file merge"
    APPOINTMENT_CANCEL = "appointment_cancel", "Appointment cancellation"
    ADMISSION_CANCEL = "admission_cancel", "Admission made in error"
    BATCH_HOLD = "batch_hold", "Batch put on hold"
    BATCH_RELEASE = "batch_release", "Batch released from hold"


@pghistory.track(*_full_history())
class ReasonCode(models.Model):
    """Configurable reasons for cancellations, discounts, refunds, overrides (FEATURES 13.5).

    Invariant 4: every cancellation, discount, refund, transfer confirmation/rejection and
    override stores a ``ReasonCode`` of the matching category plus free text.
    """

    category = models.CharField(max_length=40, choices=ReasonCategory.choices, db_index=True)
    code = models.CharField(max_length=40)
    label_ar = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)
    requires_note = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering: ClassVar[list[str]] = ["category", "sort_order", "code"]
        verbose_name = "reason code"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["category", "code"], name="core_reasoncode_unique"),
            models.CheckConstraint(
                condition=models.Q(category__in=ReasonCategory.values),
                name="core_reasoncode_category_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.category}/{self.code}"


@pghistory.track(*_full_history())
class Department(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering: ClassVar[list[str]] = ["sort_order", "code"]

    def __str__(self) -> str:
        return self.name_en or self.code


@pghistory.track(*_full_history())
class Room(models.Model):
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="rooms", null=True, blank=True
    )
    code = models.CharField(max_length=20, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    active = models.BooleanField(default=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["code"]

    def __str__(self) -> str:
        return self.name_en or self.code


@pghistory.track(*_full_history())
class DoctorProfile(models.Model):
    """Clinical profile of a user who sees patients.

    ``consultation_service`` is the catalog service billed as the consultation fee line that
    a new visit with this doctor creates automatically (FEATURES 2.2).
    """

    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name="doctor_profile")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="doctors")
    specialty_ar = models.CharField(max_length=150, blank=True)
    specialty_en = models.CharField(max_length=150, blank=True)
    consultation_service = models.ForeignKey(
        "catalog.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consultation_doctors",
        help_text="Consultation fee service (kind 'consultation') for visits with this doctor.",
    )
    active = models.BooleanField(default=True)
    # --- On the public website (ADR 0029 H) ---
    qualifications_ar = models.CharField(max_length=200, blank=True)
    qualifications_en = models.CharField(max_length=200, blank=True)
    bio_ar = models.TextField(max_length=400, blank=True)
    bio_en = models.TextField(max_length=400, blank=True)
    photo = models.ForeignKey(
        "core.CenterMedia",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="doctors",
        help_text="A CenterMedia image of kind 'doctor'.",
    )
    online_bookable = models.BooleanField(
        default=False,
        help_text=(
            "Offered for online booking (ADR 0029 B). Off by default so switching booking on "
            "exposes nobody by accident."
        ),
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["user__username"]

    def __str__(self) -> str:
        return f"Dr. {self.user.display_name_en}"


# --- Notifications and login audit --------------------------------------------------------


class Notification(models.Model):
    """In-app notification for one user (FEATURES 0.13)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=60)
    payload = models.JSONField(default=dict, blank=True)
    #: Deduplication key of time-based alerts (``notify_scan``): one notification per user
    #: and key, e.g. ``shift_review_pending:2026-10-10``. Empty for event notifications.
    key = models.CharField(max_length=120, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at", "-id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "read_at"], name="core_notif_user_read_idx"),
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user", "key"],
                condition=~models.Q(key=""),
                name="core_notification_key_once",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} -> {self.user_id}"


class AuthEventKind(models.TextChoices):
    LOGIN_SUCCESS = "login_success", "Login succeeded"
    LOGIN_FAILED = "login_failed", "Login failed"
    LOGIN_LOCKED = "login_locked", "Login refused: account locked"
    ACCOUNT_LOCKED = "account_locked", "Account locked after repeated failures"
    LOGOUT = "logout", "Logout"
    PASSWORD_CHANGED = "password_changed", "Password changed"
    PASSWORD_CHANGE_FAILED = "password_change_failed", "Password change rejected"
    LOGIN_THROTTLED = "login_throttled", "Login refused: too many failures from this address"
    ACCOUNT_UNLOCKED = "account_unlocked", "Account unlocked by an administrator"
    PASSWORD_RESET = "password_reset", "Password reset by an administrator"


class AuthEvent(models.Model):
    """Append-only session and login audit (FEATURES 14.4). Protected by a DB trigger."""

    kind = models.CharField(max_length=30, choices=AuthEventKind.choices)
    # PROTECT: audited users are deactivated, never deleted (rows here are immutable).
    user = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="auth_events"
    )
    username = models.CharField(max_length=150, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at", "-id"]
        triggers: ClassVar[list[pgtrigger.Trigger]] = [
            pgtrigger.Protect(
                name="append_only",
                operation=pgtrigger.Update | pgtrigger.Delete,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.username} @ {self.created_at:%Y-%m-%d %H:%M}"


class ThrottleScope(models.TextChoices):
    IP = "ip", "Failed logins per client address"
    USERNAME = "username", "Failed logins for a username that does not exist"


class LoginThrottle(models.Model):
    """Login abuse counters that are not stored on a ``User`` row (FEATURES 14.4).

    * ``scope=ip``: failed logins per client address in a fixed window
      (``domain.throttle``); over the limit, logins from that address get 429.
    * ``scope=username``: the lockout state (``domain.lockout``) of a username that has no
      account, so unknown and existing usernames lock the same way and the 423 response
      cannot be used to find out which usernames exist.

    Rows are bookkeeping, not audit (that is ``AuthEvent``); expired rows are removed by
    ``manage.py maintenance``.
    """

    scope = models.CharField(max_length=10, choices=ThrottleScope.choices)
    key = models.CharField(max_length=150)
    count = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["scope", "key"], name="core_loginthrottle_unique"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["updated_at"], name="core_throttle_updated_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.scope}:{self.key}={self.count}"

    @property
    def window_state(self) -> WindowState:
        return WindowState(count=self.count, window_started_at=self.window_started_at)

    @property
    def lock_state(self) -> LockState:
        return LockState(failed_count=self.count, locked_until=self.locked_until)
