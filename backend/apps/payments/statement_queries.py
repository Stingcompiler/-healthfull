"""What the bank statement screens show (FEATURES 6.10, ADR 0034). Reads only.

Everything returned here may hold other people's names: every caller is behind
``payments.bank_statements`` at the router.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import timedelta
from typing import Any

from django.db.models import Count, Q

from api.pagination import paginate
from apps.billing import queries as bq
from apps.core.models import User
from apps.payments import queries, statements
from apps.payments.models import (
    BANK_METHODS,
    Bank,
    BankDeposit,
    BankStatement,
    Payment,
    PaymentMethod,
    Verification,
)
from apps.payments.statements import BankMatching
from domain import bank_matching as bm
from domain.errors import DomainError
from domain.money import money

__all__ = ["bank_by_code", "matches", "overview", "statement_json", "statements_of", "unclaimed"]


def bank_by_code(code: str) -> Bank:
    found = Bank.objects.filter(code__iexact=code.strip()).first()
    if found is None:
        raise DomainError("BANK_REQUIRED", "Choose a bank from the list", bank=code[:40])
    return found


# --- statements ------------------------------------------------------------------------------


def _statements() -> Any:
    return BankStatement.objects.select_related("bank", "loaded_by", "removed_by").annotate(
        used=Count("rows__deposit__match", distinct=True)
    )


def _statement_json(s: Any) -> dict[str, Any]:
    return {
        "id": s.pk,
        "bank": bq.name_json(s.bank),
        "original_filename": s.original_filename,
        "period_from": s.period_from,
        "period_to": s.period_to,
        "incoming_rows": s.incoming_rows,
        "new_rows": s.new_rows,
        "outgoing_rows": s.outgoing_rows,
        "unread_rows": s.unread_rows,
        "loaded_by": bq.user_json(s.loaded_by),
        "loaded_at": s.loaded_at,
        "confirmed_payments": s.used,
        "removed_by": bq.user_json(s.removed_by),
        "removed_at": s.removed_at,
        "remove_reason": s.remove_reason,
    }


def statement_json(statement_id: int) -> dict[str, Any]:
    return _statement_json(_statements().get(pk=statement_id))


def statements_of(bank: Bank, *, page: int, page_size: int) -> dict[str, Any]:
    """The bank's loaded statements, newest first, the removed ones marked."""
    data = paginate(_statements().filter(bank=bank).order_by("-loaded_at", "-id"), page, page_size)
    data["items"] = [_statement_json(s) for s in data["items"]]
    return data


# --- the lists -------------------------------------------------------------------------------


def _split(matching: BankMatching) -> dict[str, list[Payment]]:
    """The claims by what a person does next, oldest first.

    * ``ready``: exact, may be confirmed together.
    * ``review``: something fits but a person must look; also a payment already confirmed by
      hand whose reference the bank lists with another amount.
    * ``missing``: no deposit, although the statements cover its day.
    * ``uncovered``: no deposit, and no statement covers its day: nothing is known.

    Card payments never count as missing: a bank settles a day's cards in one sum.
    """
    lists: dict[str, list[Payment]] = {"ready": [], "review": [], "missing": [], "uncovered": []}
    for p in sorted(matching.payments.values(), key=lambda p: (statements.claimed_day(p), p.pk)):
        grade = matching.outcome(p.pk).grade
        pending = p.verification == Verification.PENDING
        if grade is bm.Grade.NONE:
            if p.method == PaymentMethod.CARD:
                continue
            if matching.coverage.around(statements.claimed_day(p)) is not None:
                lists["missing"].append(p)
            elif pending:
                lists["uncovered"].append(p)
        elif pending:
            lists["ready" if grade is bm.Grade.EXACT else "review"].append(p)
        elif grade is bm.Grade.AMOUNT_DIFFERS:
            lists["review"].append(p)
    return lists


def overview(bank: Bank) -> dict[str, Any]:
    """The bank's covered days and how many payments and deposits each list holds."""
    matching = statements.bank_matching(bank)
    live = BankStatement.objects.filter(bank=bank, removed_at__isnull=True)
    return {
        "bank": bq.name_json(bank),
        "covered": [
            {"period_from": first, "period_to": last} for first, last in matching.coverage.spans()
        ],
        "unread_rows": sum(len(rows) for rows in live.values_list("unread_rows", flat=True)),
        "counts": {
            **{key: len(rows) for key, rows in _split(matching).items()},
            "unclaimed": len(matching.result.unclaimed),
        },
    }


def _deposits(ids: Iterable[int]) -> dict[int, BankDeposit]:
    return {d.pk: d for d in BankDeposit.objects.filter(pk__in=set(ids)).prefetch_related("rows")}


def _deposit_json(d: BankDeposit) -> dict[str, Any]:
    first = min(d.rows.all(), key=lambda r: r.statement_id)
    return {
        "id": d.pk,
        "booked_on": d.booked_on,
        "amount": str(money(d.amount)),
        "reference": d.reference,
        "reference_damaged": bool(d.reference) and not d.reference_norm,
        "description": d.description,
        "sender": d.sender,
        "statement_id": first.statement_id,
        "row_no": first.row_no,
    }


def _domain(d: BankDeposit) -> bm.Deposit:
    return bm.Deposit(d.pk, d.reference_norm, d.description, d.amount, d.booked_on)


def matches(bank: Bank, which: str, *, viewer: User, page: int, page_size: int) -> dict[str, Any]:
    """One of the lists of claimed transfers, each with the deposits that may be its."""
    matching = statements.bank_matching(bank)
    data = paginate(_split(matching)[which], page, page_size)
    claimed: Sequence[Payment] = data["items"]
    full = {p.pk: p for p in queries.payments_by_id([p.pk for p in claimed])}
    deposits = _deposits(i for p in claimed for i in matching.outcome(p.pk).deposits)
    items = []
    for row in claimed:
        p = full[row.pk]
        outcome = matching.outcome(p.pk)
        day = statements.claimed_day(p)
        span = matching.coverage.around(day)
        items.append(
            {
                "payment": queries.payment_json(p),
                "grade": str(outcome.grade),
                "self_recorded": viewer.pk in (p.created_by_id, p.shift.cashier_id),
                "candidates": [
                    {
                        **_deposit_json(d),
                        "reference_matches": bm.names_reference(_domain(d), p.reference_norm),
                        "amount_matches": d.amount == p.amount,
                        "days_apart": abs((d.booked_on - day).days),
                    }
                    for d in (deposits[i] for i in outcome.deposits if i in deposits)
                ],
                "covered": (
                    {"period_from": span[0], "period_to": span[1]} if span is not None else None
                ),
                "near_edge": matching.coverage.is_edge(day),
            }
        )
    data["items"] = items
    return data


def unclaimed(bank: Bank, *, page: int, page_size: int) -> dict[str, Any]:
    """Deposits no payment names, oldest first, with the payments that may still be theirs."""
    matching = statements.bank_matching(bank)
    data = paginate(matching.result.unclaimed, page, page_size)
    found = _deposits(data["items"])
    shown = [found[i] for i in data["items"] if i in found]
    data["items"] = [
        {**_deposit_json(d), "payments": hints} for d, hints in _with_hints(bank, shown)
    ]
    return data


def _with_hints(
    bank: Bank, deposits: Sequence[BankDeposit]
) -> list[tuple[BankDeposit, list[dict[str, Any]]]]:
    if not deposits:
        return []
    near = timedelta(days=bm.WEAK_DAYS)
    days = [d.booked_on for d in deposits]
    candidates = Payment.objects.filter(
        Q(verification=Verification.REJECTED)
        | Q(transfer_date__range=(min(days) - near, max(days) + near)),
        bank=bank,
        method__in=BANK_METHODS,
        reversal_of__isnull=True,
        bank_match__isnull=True,
        amount__in={d.amount for d in deposits},
    ).order_by("id")
    out = []
    for d in deposits:
        hints = []
        for p in candidates:
            if p.amount != d.amount:
                continue
            by = None
            if bm.names_reference(_domain(d), p.reference_norm):
                by = "reference"
            elif (
                p.verification != Verification.REJECTED
                and abs(statements.claimed_day(p) - d.booked_on) <= near
            ):
                by = "amount"
            if by is not None:
                hints.append(
                    {
                        "payment_id": p.pk,
                        "number": p.number,
                        "verification": p.verification,
                        "by": by,
                    }
                )
        out.append((d, hints[:5]))
    return out
