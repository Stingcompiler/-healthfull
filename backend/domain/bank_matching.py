"""Claimed transfers against the deposits of a bank's statements (FEATURES 6.10, ADR 0034).

Pure and read-only: the result is a **proposal**. Money changes state only when a person
confirms through ``payments.services.confirm_transfer``.

A claim is a payment the center recorded; a deposit is an incoming statement row no payment
was confirmed with yet. All of one bank. Grades of a claim:

* ``exact``: one deposit carries its reference and amount, near its day, and no other waiting
  claim names that deposit, whatever its amount (one notice shown twice). The only grade that
  may be confirmed as part of a selection.
* ``date_differs``: reference and amount agree, the day is far.
* ``amount_differs``: the reference is there with another amount. Never confirmable here.
* ``weak``: same amount near the day, the reference is absent or another one.
* ``several``: more than one deposit fits, or more than one claim fits the deposit.
* ``none``: nothing in the statements fits.

Claims already ``settled`` (confirmed by hand, or other money the center knows of) take their
deposit first, so a second claim on a used reference finds nothing.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Final

from domain.bank_statement import match_key

__all__ = [
    "REFERENCE_DAYS",
    "WEAK_DAYS",
    "Claim",
    "Coverage",
    "Deposit",
    "Grade",
    "Matching",
    "Outcome",
    "match",
    "names_reference",
]

#: A transfer may reach the statement days after it was made (weekend, holidays).
REFERENCE_DAYS: Final = 3
#: Without the reference only the amount and the day speak, so the day must be close.
WEAK_DAYS: Final = 1
#: Shorter references are too common to prove anything.
_MIN_REFERENCE: Final = 4
_MIN_IN_TEXT: Final = 6
_MAX_SPAN: Final = 8


class Grade(StrEnum):
    EXACT = "exact"
    DATE_DIFFERS = "date_differs"
    AMOUNT_DIFFERS = "amount_differs"
    WEAK = "weak"
    SEVERAL = "several"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Claim:
    id: str
    reference_norm: str
    amount: Decimal
    on: date
    #: Its money is already accounted for: confirmed by hand, or not a patient's transfer.
    settled: bool = False


@dataclass(frozen=True, slots=True)
class Deposit:
    id: int
    reference_norm: str
    description: str
    amount: Decimal
    on: date


@dataclass(frozen=True, slots=True)
class Outcome:
    grade: Grade
    #: The deposits that fit, best first.
    deposits: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Matching:
    outcomes: Mapping[str, Outcome] = field(default_factory=dict)
    #: Deposits no claim names by reference, oldest first.
    unclaimed: tuple[int, ...] = ()


# --- a reference inside a description -------------------------------------------------------

_BREAK = "\n"
#: Dates, times and money in a description are not references, even when their digits agree.
_NOT_REFERENCES = re.compile(
    r"(?<!\d)(?:\d{1,2}[-/.]\d{1,2}[-/.](?:\d{4}|\d{2})|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}:\d{2}(?::\d{2})?|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2})(?!\d)"
)
_CHUNK = re.compile(r"\d+|[^\W\d_]+")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _keys_in(text: str, wanted: frozenset[str]) -> set[str]:
    """The keys of ``wanted`` that ``text`` holds as whole words or numbers, possibly written
    with spaces or dashes (``FT-12 345``). ``123456`` is never found inside ``99123456``."""
    found: set[str] = set()
    folded = unicodedata.normalize("NFKC", text).translate(_DIGITS).upper()
    for part in _NOT_REFERENCES.sub(_BREAK, folded).split(_BREAK):
        chunks = _CHUNK.findall(part)
        for start in range(len(chunks)):
            joined = ""
            for chunk in chunks[start : start + _MAX_SPAN]:
                joined += chunk
                key = match_key(joined)
                if len(joined) >= _MIN_IN_TEXT and key in wanted:
                    found.add(key)
    return found


def _named(deposit: Deposit, wanted: frozenset[str]) -> set[str]:
    own = match_key(deposit.reference_norm)
    found = {own} & wanted
    return found | _keys_in(deposit.description, wanted) if deposit.description else found


def _wanted(references: Iterable[str]) -> frozenset[str]:
    """The keys worth looking for (long enough to prove something)."""
    return frozenset(match_key(r) for r in references if len(r) >= _MIN_REFERENCE) - {""}


def names_reference(deposit: Deposit, reference_norm: str) -> bool:
    """Whether the deposit carries this reference, in its own column or its description."""
    return bool(_named(deposit, _wanted([reference_norm])))


# --- matching --------------------------------------------------------------------------------


def _apart(claim: Claim, deposit: Deposit) -> int:
    return abs((claim.on - deposit.on).days)


def match(claims: Sequence[Claim], deposits: Sequence[Deposit]) -> Matching:
    """Grade every claim against the free deposits. The order of the inputs never matters."""
    ordered = sorted(claims, key=lambda c: (c.on, c.id))
    pool = {d.id: d for d in sorted(deposits, key=lambda d: (d.on, d.id))}
    wanted = _wanted(c.reference_norm for c in ordered)
    by_key: dict[str, list[int]] = defaultdict(list)
    for d in pool.values():
        for key in _named(d, wanted):
            by_key[key].append(d.id)

    outcomes: dict[str, Outcome] = {}
    taken: set[int] = set()

    def named_by(claim: Claim) -> list[Deposit]:
        """Free deposits with the claim's reference: right amount first, then nearest day."""
        if len(claim.reference_norm) < _MIN_REFERENCE:
            return []
        ids = by_key.get(match_key(claim.reference_norm), ())
        found = [pool[i] for i in ids if i not in taken]
        return sorted(found, key=lambda d: (d.amount != claim.amount, _apart(claim, d), d.id))

    # 1. Settled money takes its deposit, so nothing else can be confirmed with it. Claims
    #    with the right amount choose first.
    settled = [c for c in ordered if c.settled]
    for need_amount in (True, False):
        for claim in settled:
            found = [] if claim.id in outcomes else named_by(claim)
            if not found or (need_amount and found[0].amount != claim.amount):
                continue
            taken.add(found[0].id)
            grade = Grade.EXACT if found[0].amount == claim.amount else Grade.AMOUNT_DIFFERS
            outcomes[claim.id] = Outcome(grade, (found[0].id,))
    left = [c for c in settled if c.id not in outcomes]

    # 2. Waiting claims by reference.
    waiting = [c for c in ordered if not c.settled]
    options = {c.id: named_by(c) for c in waiting}
    full: dict[str, list[Deposit]] = {
        c.id: [d for d in options[c.id] if d.amount == c.amount and _apart(c, d) <= REFERENCE_DAYS]
        for c in waiting
    }
    rivals: dict[int, int] = defaultdict(int)
    for c in waiting:
        for d in options[c.id]:
            rivals[d.id] += 1  # whatever its amount: two claims on one reference need a look
    sure: set[int] = set()
    unnamed: list[Claim] = []
    for c in waiting:
        found = options[c.id]
        if not found:
            unnamed.append(c)
            continue
        same_amount = [d for d in found if d.amount == c.amount]
        if len(full[c.id]) == 1 and rivals[full[c.id][0].id] == 1:
            outcomes[c.id] = Outcome(Grade.EXACT, (full[c.id][0].id,))
        elif len(same_amount) == 1 and rivals[same_amount[0].id] == 1:
            outcomes[c.id] = Outcome(Grade.DATE_DIFFERS, (same_amount[0].id,))
        elif same_amount:
            outcomes[c.id] = Outcome(Grade.SEVERAL, tuple(d.id for d in same_amount))
        else:
            grade = Grade.AMOUNT_DIFFERS if len(found) == 1 else Grade.SEVERAL
            outcomes[c.id] = Outcome(grade, tuple(d.id for d in found))
        sure.update(d.id for d in same_amount)

    # 3. No reference: amount and day, among deposits nobody names with the right amount.
    loose: dict[Decimal, list[Deposit]] = defaultdict(list)
    for d in pool.values():
        if d.id not in taken and d.id not in sure:
            loose[d.amount].append(d)

    def near(claim: Claim) -> list[Deposit]:
        found = [d for d in loose.get(claim.amount, ()) if _apart(claim, d) <= WEAK_DAYS]
        return sorted(found, key=lambda d: (_apart(claim, d), d.id))

    for c in unnamed:
        found = near(c)
        grade = Grade.NONE if not found else Grade.WEAK if len(found) == 1 else Grade.SEVERAL
        outcomes[c.id] = Outcome(grade, tuple(d.id for d in found))

    # 4. Settled claims without their reference: each needs a deposit of its own. Earliest
    #    first is the best possible pairing because every claim looks equally far.
    used: set[int] = set()
    for claim in left:
        fits = [d for d in loose.get(claim.amount, ()) if d.id not in used]
        fits = [d for d in fits if _apart(claim, d) <= WEAK_DAYS]
        if fits:
            used.add(fits[0].id)
            outcomes[claim.id] = Outcome(Grade.WEAK, (fits[0].id,))
        else:
            outcomes[claim.id] = Outcome(Grade.NONE)

    named = {d.id for found in options.values() for d in found}
    return Matching(outcomes, tuple(i for i in pool if i not in taken and i not in named))


# --- what the statements cover ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Coverage:
    """The days a bank's loaded statements speak for.

    ``periods`` are ``(first, last, loaded on)``. A day is covered only when it had ended
    before the statement was loaded: a file taken at noon says nothing about the evening.
    """

    periods: tuple[tuple[date, date, date], ...] = ()

    def spans(self) -> tuple[tuple[date, date], ...]:
        """The covered days as separate periods, earliest first."""
        merged: list[tuple[date, date]] = []
        one = timedelta(days=1)
        for first, last, loaded in sorted(self.periods):
            end = min(last, loaded - one)
            if end < first:
                continue
            if merged and first <= merged[-1][1] + one:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((first, end))
        return tuple(merged)

    def around(self, day: date) -> tuple[date, date] | None:
        """The covered period ``day`` falls in, or None."""
        return next((s for s in self.spans() if s[0] <= day <= s[1]), None)

    def is_edge(self, day: date) -> bool:
        """Whether a covered day is so near the end of its period that the money may stand in
        the next (or the earlier) statement."""
        span = self.around(day)
        if span is None:
            return False
        slack = timedelta(days=REFERENCE_DAYS)
        return day - span[0] < slack or span[1] - day < slack
