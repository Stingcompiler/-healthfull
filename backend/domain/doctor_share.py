"""Doctor fee share: which rule governs a line, what it earns, and a statement's totals (ADR 0035).

A **rule** gives the performing doctor a percent of the money or a fixed amount per unit. It
reaches one service, or every service of a kind; for one doctor, or for all of them; from its
first day through its last. Two rules never have the same reach on one day, so exactly one
governs a line: a doctor's own rule before a rule for all doctors, then a service's rule
before its kind's (:class:`RuleBook`). The rule is that of the day the service was performed.

What a line has **earned** is always computed as a running total, from the money of the line
as it stands (:func:`earned`):

* basis ``billed``: the net billed amount (gross less discount less credit notes), whoever pays
  and whenever. A write-off is the center's loss, not the doctor's.
* basis ``collected``: the part of that net amount that was received, patient and payer alike.

A percent is taken of that base. A fixed amount never exceeds the line's net amount (a free
follow-up earns nothing) and, on collected money, is earned in proportion to what came in. So
``0 <= share <= base``, and the center keeps ``base - share``.

A **statement** line is the difference between the running total and what earlier statements
already gave for the same line. Money taken back therefore shows as a negative line of the
statement being prepared, and an approved statement never changes. A statement below zero is
not paid: the next one starts from it (:func:`statement_totals`).

Error codes: ``SHARE_RULE_INVALID``, ``SHARE_RULE_OVERLAP``, ``SHARE_RULE_CHANGES_EARNED``,
``SHARE_RULE_PERIOD_CLOSED``, ``SHARE_RULE_ENDED``, ``SHARE_RULE_END_PAST``,
``SHARE_RULE_STARTED``, ``DOCTOR_STATEMENT_PERIOD_OPEN``, ``DOCTOR_STATEMENT_SELF_APPROVAL``,
``INVALID_AMOUNT``, ``INVALID_PERCENT``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum

from domain.errors import DomainError
from domain.money import (
    HUNDRED,
    ZERO,
    percent_of,
    q,
    require_money,
    require_non_negative,
    split_percent,
    sum_money,
)

__all__ = [
    "SHARE_KINDS",
    "Earned",
    "LineMoney",
    "RuleBook",
    "ShareBasis",
    "ShareMethod",
    "ShareRule",
    "StatementTotals",
    "Terms",
    "check_new_rule",
    "check_rule_cancel",
    "check_rule_end",
    "earned",
    "entitlement",
    "fill_in_order",
    "month_end",
    "month_start",
    "next_day",
    "next_month",
    "overlap",
    "require_independent_approver",
    "require_period_over",
    "statement_totals",
]

#: Service kinds a doctor performs. Drugs, consumables and bed nights are not a doctor's work,
#: and a share of a prescription would pay for prescribing.
SHARE_KINDS = frozenset({"consultation", "lab", "procedure"})


class ShareMethod(StrEnum):
    PERCENT = "percent"
    FIXED = "fixed"


class ShareBasis(StrEnum):
    BILLED = "billed"
    COLLECTED = "collected"


def _invalid(message: str, field: str) -> DomainError:
    return DomainError("SHARE_RULE_INVALID", message, field=field)


@dataclass(frozen=True, slots=True)
class Terms:
    """What a rule gives: ``percent`` of the base, or ``amount`` per unit; on which base."""

    method: ShareMethod
    basis: ShareBasis
    percent: Decimal | None = None
    amount: Decimal | None = None

    def __post_init__(self) -> None:
        if self.method is ShareMethod.PERCENT:
            if self.percent is None or self.amount is not None:
                raise _invalid("A percent rule has a percent and no amount", "percent")
            if (
                not self.percent.is_finite()
                or not ZERO <= self.percent <= HUNDRED
                or q(self.percent) != self.percent
            ):
                raise _invalid("The percent is between 0 and 100, with two decimals", "percent")
        else:
            if self.amount is None or self.percent is not None:
                raise _invalid("A fixed rule has an amount and no percent", "amount")
            require_non_negative(self.amount, "amount")


@dataclass(frozen=True, slots=True)
class ShareRule:
    """One dated rule. ``service_id`` None: every service of ``kind``. ``doctor_id`` None: every
    doctor. ``ends_on`` is the last day it covers (None: no end)."""

    id: int
    kind: str
    terms: Terms
    starts_on: date
    ends_on: date | None = None
    doctor_id: int | None = None
    service_id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in SHARE_KINDS:
            raise _invalid("Doctors have no share in this kind of service", "service_kind")
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise _invalid("The rule ends before it starts", "ends_on")

    @property
    def rank(self) -> tuple[bool, bool]:
        """Higher wins: a doctor's own rule first, then a rule for the service itself."""
        return (self.doctor_id is not None, self.service_id is not None)

    @property
    def reach(self) -> tuple[int | None, int | None, str]:
        """Two rules of one reach may not share a day."""
        return (self.doctor_id, self.service_id, "" if self.service_id is not None else self.kind)

    def in_force(self, day: date) -> bool:
        return self.starts_on <= day and (self.ends_on is None or day <= self.ends_on)

    def meets(self, start: date, end: date | None) -> bool:
        """Whether any day of ``[start, end]`` is covered."""
        return (end is None or self.starts_on <= end) and (
            self.ends_on is None or start <= self.ends_on
        )

    def may_govern_with(self, other: ShareRule) -> bool:
        """Whether one line could fall under both, were they in force on its day."""
        doctors = (
            self.doctor_id is None or other.doctor_id is None or self.doctor_id == other.doctor_id
        )
        if self.service_id is not None and other.service_id is not None:
            return doctors and self.service_id == other.service_id
        return doctors and self.kind == other.kind


def _reaches(
    doctor_id: int, service_id: int, kind: str
) -> tuple[tuple[int | None, int | None, str], ...]:
    """Every reach that holds a line of this doctor and service, the strongest first."""
    return (
        (doctor_id, service_id, ""),
        (doctor_id, None, kind),
        (None, service_id, ""),
        (None, None, kind),
    )


class RuleBook:
    """The rules of a center, answering which one governs a line."""

    def __init__(self, rules: Iterable[ShareRule]) -> None:
        self._by_reach: dict[tuple[int | None, int | None, str], list[ShareRule]] = defaultdict(
            list
        )
        for rule in rules:
            for other in self._by_reach[rule.reach]:
                if rule.meets(other.starts_on, other.ends_on):
                    raise overlap(rule, other)
            self._by_reach[rule.reach].append(rule)

    def __bool__(self) -> bool:
        return bool(self._by_reach)

    def find(self, *, doctor_id: int, service_id: int, kind: str, day: date) -> ShareRule | None:
        """The rule of ``day`` for this doctor and service, or None (nothing is earned)."""
        for reach in _reaches(doctor_id, service_id, kind):
            for rule in self._by_reach.get(reach, ()):
                if rule.in_force(day):
                    return rule
        return None


def overlap(rule: ShareRule, other: ShareRule) -> DomainError:
    return DomainError(
        "SHARE_RULE_OVERLAP",
        "Another rule for the same doctor and services covers some of these days",
        rule_id=other.id or rule.id,
        starts_on=other.starts_on.isoformat(),
        ends_on=other.ends_on.isoformat() if other.ends_on else None,
    )


def check_new_rule(
    rule: ShareRule,
    existing: Iterable[ShareRule],
    *,
    today: date,
    closed_through: date | None = None,
) -> None:
    """Refuse a rule that overlaps another or rewrites what doctors already earned.

    From tomorrow on nothing is earned yet, so any rule may start. A rule that starts today or
    earlier (a center that begins in the middle of a month) may only give a share where there
    was none: not over days another, weaker rule already governed, nor in a month whose
    statement is approved (``closed_through``: the last day of the latest approved statement of
    the doctors the rule reaches).

    Raises:
        DomainError: ``SHARE_RULE_OVERLAP``, ``SHARE_RULE_CHANGES_EARNED``,
            ``SHARE_RULE_PERIOD_CLOSED``.
    """
    for other in existing:
        if other.reach == rule.reach and rule.meets(other.starts_on, other.ends_on):
            raise overlap(rule, other)
        if (
            rule.starts_on <= today
            and rule.rank > other.rank
            and rule.may_govern_with(other)
            and other.meets(
                rule.starts_on, today if rule.ends_on is None else min(rule.ends_on, today)
            )
        ):
            raise DomainError(
                "SHARE_RULE_CHANGES_EARNED",
                "Services of these days already earned a share under another rule",
                rule_id=other.id,
                first_day=next_day(today).isoformat(),
            )
    if closed_through is not None and rule.starts_on <= closed_through:
        raise DomainError(
            "SHARE_RULE_PERIOD_CLOSED",
            "A statement of these days is already approved",
            closed_through=closed_through.isoformat(),
        )


def check_rule_end(
    rule: ShareRule, last_day: date, *, today: date, others: Iterable[ShareRule] = ()
) -> None:
    """A rule may end today or later: the days it covered stay covered. Its end may also move
    later, but not over one of the ``others``.

    Raises:
        DomainError: ``SHARE_RULE_ENDED`` (its last day has passed), ``SHARE_RULE_END_PAST``,
            ``SHARE_RULE_INVALID`` (before it starts: cancel it instead), ``SHARE_RULE_OVERLAP``.
    """
    if rule.ends_on is not None and rule.ends_on < today:
        raise DomainError(
            "SHARE_RULE_ENDED", "The rule has already ended", ends_on=rule.ends_on.isoformat()
        )
    if last_day < today:
        raise DomainError(
            "SHARE_RULE_END_PAST",
            "The last day is today or later: earlier days already earned under the rule",
            today=today.isoformat(),
        )
    if last_day < rule.starts_on:
        raise _invalid("The rule ends before it starts", "ends_on")
    ended = replace(rule, ends_on=last_day)
    for other in others:
        if other.reach == rule.reach and ended.meets(other.starts_on, other.ends_on):
            raise overlap(ended, other)


def check_rule_cancel(rule: ShareRule, *, today: date) -> None:
    """Only a rule that has not started may be removed; any other is ended."""
    if rule.starts_on <= today:
        raise DomainError(
            "SHARE_RULE_STARTED",
            "The rule has started: end it instead",
            starts_on=rule.starts_on.isoformat(),
        )


# --- what a line earned ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LineMoney:
    """The money of one line as it stands: ``units`` and ``net`` after credit notes, and how much
    of ``net`` was received."""

    units: int
    net: Decimal
    collected: Decimal

    def __post_init__(self) -> None:
        if isinstance(self.units, bool) or not isinstance(self.units, int) or self.units < 0:
            raise DomainError("INVALID_QUANTITY", "units must be a whole number >= 0")
        require_non_negative(self.net, "net")
        require_non_negative(self.collected, "collected")
        if self.collected > self.net:
            raise DomainError(
                "INVALID_AMOUNT",
                "A line cannot have collected more than its net amount",
                field="collected",
                net=str(self.net),
                collected=str(self.collected),
            )


@dataclass(frozen=True, slots=True)
class Earned:
    """``base`` is the money the share was taken from; the center keeps the rest of it."""

    base: Decimal
    share: Decimal

    @property
    def center(self) -> Decimal:
        return self.base - self.share


def entitlement(terms: Terms, money: LineMoney) -> Decimal:
    """The share of the line once all its money is in. Never above its net amount."""
    if terms.method is ShareMethod.PERCENT:
        assert terms.percent is not None  # noqa: S101 - Terms checks it
        return percent_of(money.net, terms.percent)
    assert terms.amount is not None  # noqa: S101 - Terms checks it
    return min(q(terms.amount * money.units), money.net)


def earned(terms: Terms, money: LineMoney) -> Earned:
    """The running total a line has earned (see the module docstring)."""
    if terms.basis is ShareBasis.BILLED:
        return Earned(money.net, entitlement(terms, money))
    if terms.method is ShareMethod.PERCENT:
        assert terms.percent is not None  # noqa: S101 - Terms checks it
        share, _ = split_percent(money.collected, terms.percent)
        return Earned(money.collected, share)
    if money.net == 0:
        return Earned(ZERO, ZERO)
    with localcontext() as ctx:
        ctx.prec = 60
        share = q(entitlement(terms, money) * money.collected / money.net)
    return Earned(money.collected, share)


def fill_in_order(dues: Sequence[Decimal], received: Decimal) -> list[Decimal]:
    """How much of ``received`` each line of an invoice holds: money on an invoice pays its
    lines in line order, the rule settlement uses (``domain.invoice.invoice_position``)."""
    left = max(require_money(received, "received"), ZERO)
    out = []
    for due in dues:
        part = min(left, max(due, ZERO))
        left -= part
        out.append(part)
    return out


# --- statements ----------------------------------------------------------------------------


def next_day(day: date) -> date:
    return day + timedelta(days=1)


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def month_end(day: date) -> date:
    return next_month(day) - timedelta(days=1)


@dataclass(frozen=True, slots=True)
class StatementTotals:
    """``net = lines_total + carried_in``. ``due`` is what may be paid; a negative ``net`` is
    carried to the next statement as its ``carried_in``."""

    lines_total: Decimal
    carried_in: Decimal

    @property
    def net(self) -> Decimal:
        return self.lines_total + self.carried_in

    @property
    def due(self) -> Decimal:
        return max(self.net, ZERO)

    @property
    def carried_out(self) -> Decimal:
        return min(self.net, ZERO)


def statement_totals(
    shares: Iterable[Decimal], *, previous_net: Decimal | None = None
) -> StatementTotals:
    """Totals of a statement after ``previous_net`` (the net of the doctor's last approved
    statement, None for the first). Only a negative one is carried in: a positive one is owed on
    its own statement."""
    before = require_money(previous_net, "previous_net") if previous_net is not None else ZERO
    return StatementTotals(sum_money(shares), min(before, ZERO))


def require_period_over(period_end: date, *, today: date) -> None:
    """A month is approved once it is over: until then its last days are still being earned."""
    if today <= period_end:
        raise DomainError(
            "DOCTOR_STATEMENT_PERIOD_OPEN",
            "The month is not over yet",
            period_end=period_end.isoformat(),
        )


def require_independent_approver(*, approver_id: int, doctor_user_id: int) -> None:
    """Nobody approves their own share."""
    if approver_id == doctor_user_id:
        raise DomainError(
            "DOCTOR_STATEMENT_SELF_APPROVAL", "A doctor does not approve their own statement"
        )
