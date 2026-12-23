"""Bank statements: load a file, propose matches, confirm with a deposit (FEATURES 6.10).

ADR 0034. Loading a statement changes no payment: it stores the incoming rows as
``BankDeposit`` and :func:`bank_matching` compares them with the claimed transfers. Money
changes state only in :func:`confirm_with_deposit`, which calls the one confirmation service
(``payments.services.confirm_transfer``: permission, second person, note, ledger) and ties the
deposit to the payment in the same transaction. Nothing here ever rejects a payment.

Statement rows hold other people's names and references. They are returned only to holders of
``payments.bank_statements``, and no error or log line of this module carries a cell.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pghistory
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import User
from apps.core.services import require_permission
from apps.imports import reader
from apps.payments import services as pay
from apps.payments.models import (
    BANK_METHODS,
    Bank,
    BankDeposit,
    BankMatch,
    BankStatement,
    BankStatementLayout,
    BankStatementRow,
    CashHandover,
    HandoverDestination,
    Payment,
    Verification,
)
from domain import bank_matching as bm
from domain import bank_statement as bs
from domain.errors import DomainError
from domain.money import ZERO, money
from domain.payments import normalize_reference

__all__ = [
    "MAX_FILE_BYTES",
    "MAX_ROWS",
    "MAX_SELECTION",
    "BankMatching",
    "Reading",
    "Selected",
    "bank_matching",
    "confirm_selection",
    "confirm_with_deposit",
    "coverage",
    "inspect",
    "load_statement",
    "preview",
    "read_statement",
    "remove_statement",
]

PERMISSION = "payments.bank_statements"
MAX_FILE_BYTES = reader.MAX_FILE_BYTES
#: Rows of one statement (a busy month of a center is far below; longer files are split).
MAX_ROWS = 5000
#: Blank rows count too: a sheet "used" down to row 1,048,576 is not read to the end.
_MAX_SCANNED = 50_000
_MAX_COLUMNS = 60
#: The header stands within the first rows, under the bank's title block.
_HEADER_ROWS = 60
MAX_SELECTION = 100
#: Money confirmed by hand this long before the first covered day may still reach the bank's
#: file inside it, and must keep its deposit.
_SETTLED_BEFORE = timedelta(days=30)


# --- reading a file --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reading:
    """What a file says when read with a layout."""

    movements: tuple[tuple[int, bs.Movement], ...]
    outgoing: int
    unread: tuple[tuple[int, str], ...]
    #: Every day a movement stands on, in or out.
    days: tuple[date, ...]


def _rows(filename: str, content: bytes) -> list[tuple[int, list[Any]]]:
    """The rows of the first sheet that hold anything, with their numbers in the sheet."""
    reader.check_size(content, MAX_FILE_BYTES)
    rows: list[tuple[int, list[Any]]] = []
    for number, cells in reader.read_sheet(
        filename, content, max_columns=_MAX_COLUMNS, any_delimiter=True
    ):
        if not reader.is_blank(cells):
            rows.append((number, cells))
        if len(rows) > MAX_ROWS + _HEADER_ROWS or number > _MAX_SCANNED:
            raise DomainError("IMPORT_TOO_MANY_ROWS", "Too many rows in one file", limit=MAX_ROWS)
    if not rows:
        raise DomainError("IMPORT_NO_ROWS", "The file has no rows")
    return rows


def read_statement(
    filename: str, content: bytes, layout: bs.Layout, *, today: date | None = None
) -> Reading:
    """Read a statement file with ``layout``. Stores nothing.

    Raises:
        DomainError: ``IMPORT_FILE_INVALID``, ``IMPORT_FILE_TOO_LARGE``, ``IMPORT_NO_ROWS``,
            ``IMPORT_TOO_MANY_ROWS``, ``BANK_STATEMENT_COLUMNS_MISSING`` (``missing``).
    """
    on = today or timezone.localdate()
    rows = _rows(filename, content)
    head, positions = bs.find_header([cells for _, cells in rows[:_HEADER_ROWS]], layout)
    movements: list[tuple[int, bs.Movement]] = []
    unread: list[tuple[int, str]] = []
    days: list[date] = []
    outgoing = 0
    for number, cells in rows[head + 1 :]:
        named = {role: cells[p] if p < len(cells) else None for role, p in positions.items()}
        row = bs.parse_row(named, layout, today=on)
        if row.booked_on is not None:
            days.append(row.booked_on)
        if row.movement is not None:
            movements.append((number, row.movement))
        elif row.unread is not None:
            unread.append((number, str(row.unread)))
        elif row.kind is bs.RowKind.OUTGOING:
            outgoing += 1
    if len(movements) + len(unread) + outgoing > MAX_ROWS:
        raise DomainError("IMPORT_TOO_MANY_ROWS", "Too many rows in one file", limit=MAX_ROWS)
    return Reading(tuple(movements), outgoing, tuple(unread), tuple(days))


def _saved_layout(bank: Bank) -> bs.Layout | None:
    saved = BankStatementLayout.objects.filter(bank=bank).first()
    return bs.Layout(saved.columns, bs.DateOrder(saved.date_order)) if saved else None


def inspect(
    bank: Bank, *, filename: str, content: bytes, actor: User, header_row: int | None = None
) -> dict[str, Any]:
    """The columns of a file, and the layout to start from: the one saved for the bank when
    the file has its columns, else a guess from the header words. Stores nothing.

    Raises:
        PermissionRequired: the actor lacks ``payments.bank_statements``.
        DomainError: the file errors of :func:`read_statement`.
    """
    require_permission(actor, PERMISSION)
    rows = _rows(filename, content)
    top = rows[:_HEADER_ROWS]
    saved = _saved_layout(bank)
    index: int | None = None
    layout: bs.Layout | None = None
    if header_row is not None:
        index = next((i for i, (number, _) in enumerate(top) if number == header_row), None)
    elif saved is not None:
        try:
            index, _ = bs.find_header([cells for _, cells in top], saved)
            layout = saved
        except DomainError:
            layout = None
    if index is None:
        index = bs.suggest_header([cells for _, cells in top]) or 0
    names = bs.column_names(top[index][1])
    body = [cells for _, cells in rows[index + 1 :]]
    columns = []
    for position, name in enumerate(names):
        cells = [row[position] for row in body if position < len(row)]
        texts = (bs.clean_text(c, 60) for c in cells)
        order = bs.detect_date_order(cells)
        columns.append(
            {
                "name": name,
                "samples": [t for t in texts if t][:3],
                "date_order": str(order) if order else None,
            }
        )
    return {
        "header_row": top[index][0],
        "rows": [
            {"row_no": n, "text": " | ".join(t for c in cells if (t := bs.clean_text(c, 40)))[:200]}
            for n, cells in top[:20]
        ],
        "columns": columns,
        "layout": {
            "columns": dict(layout.columns) if layout else bs.suggest_columns(names),
            "date_order": str(layout.date_order) if layout else None,
            "saved": layout is not None,
        },
    }


# --- loading ---------------------------------------------------------------------------------


def _known(movement: bs.Movement) -> bs.KnownDeposit:
    return bs.KnownDeposit(
        movement.booked_on,
        movement.amount,
        movement.reference_norm,
        bs.detail_key(movement.description, movement.sender),
    )


def _pair(
    bank: Bank, movements: Sequence[bs.Movement]
) -> tuple[list[BankDeposit], list[int | None]]:
    """The bank's stored deposits of the file's days, and which of them each row repeats."""
    if not movements:
        return [], []
    days = [m.booked_on for m in movements]
    stored = list(
        BankDeposit.objects.filter(bank=bank, booked_on__range=(min(days), max(days))).order_by(
            "id"
        )
    )
    known = [
        bs.KnownDeposit(
            d.booked_on, d.amount, d.reference_norm, bs.detail_key(d.description, d.sender)
        )
        for d in stored
    ]
    return stored, bs.pair_with_known(known, [_known(m) for m in movements])


def preview(
    bank: Bank,
    *,
    filename: str,
    content: bytes,
    columns: Mapping[str, str],
    date_order: str,
    actor: User,
    today: date | None = None,
) -> dict[str, Any]:
    """What loading the file would bring, for a person to check first. Stores nothing.

    Raises:
        PermissionRequired: the actor lacks ``payments.bank_statements``.
        DomainError: ``BANK_STATEMENT_LAYOUT_INVALID`` and the errors of
            :func:`read_statement`.
    """
    require_permission(actor, PERMISSION)
    layout = bs.validate_layout(columns, date_order)
    reading = read_statement(filename, content, layout, today=today)
    moved = [m for _, m in reading.movements]
    _, pairs = _pair(bank, moved)
    return {
        "incoming_rows": len(moved),
        "incoming_total": str(money(sum((m.amount for m in moved), ZERO))),
        "new_rows": sum(1 for p in pairs if p is None),
        "outgoing_rows": reading.outgoing,
        "unread_rows": [{"row_no": n, "code": c} for n, c in reading.unread],
        "without_reference": sum(1 for m in moved if not m.reference and not m.description),
        "damaged_references": sum(1 for m in moved if m.reference_damaged),
        "first_day": min(reading.days, default=None),
        "last_day": max(reading.days, default=None),
        "sample": [
            {
                "row_no": n,
                "booked_on": m.booked_on,
                "amount": str(money(m.amount)),
                "reference": m.reference,
                "reference_damaged": m.reference_damaged,
                "description": m.description,
                "sender": m.sender,
            }
            for n, m in reading.movements[:5]
        ],
    }


def load_statement(
    bank: Bank,
    *,
    filename: str,
    content: bytes,
    columns: Mapping[str, str],
    date_order: str,
    period_from: date,
    period_to: date,
    actor: User,
    today: date | None = None,
) -> BankStatement:
    """Store the incoming rows of a statement and remember its columns for the bank.

    Rows an earlier statement already brought are recognised (``domain.pair_with_known``), so
    the same file or an overlapping period adds nothing twice. Two loads for one bank wait
    for each other. Changes no payment.

    Raises:
        PermissionRequired: the actor lacks ``payments.bank_statements``.
        DomainError: ``BANK_STATEMENT_LAYOUT_INVALID``, the errors of :func:`read_statement`,
            ``BANK_STATEMENT_NO_MOVEMENTS``, ``BANK_STATEMENT_PERIOD_INVALID``,
            ``BANK_STATEMENT_NOT_SAVED``.
    """
    require_permission(actor, PERMISSION)
    on = today or timezone.localdate()
    layout = bs.validate_layout(columns, date_order)
    reading = read_statement(filename, content, layout, today=on)
    if not reading.days:
        raise DomainError(
            "BANK_STATEMENT_NO_MOVEMENTS",
            "No row of the file could be read as a movement",
            unread=len(reading.unread),
        )
    bs.check_period(period_from, period_to, reading.days, today=on)
    try:
        with (
            transaction.atomic(),
            pghistory.context(user=actor.pk, reason="load bank statement"),
        ):
            return _store(
                Bank.objects.select_for_update().get(pk=bank.pk),
                layout,
                reading,
                filename=filename,
                digest=hashlib.sha256(content).hexdigest(),
                period=(period_from, period_to),
                actor=actor,
            )
    except DatabaseError:
        # The database's own message would quote the row, names included: never chained,
        # never logged.
        raise DomainError("BANK_STATEMENT_NOT_SAVED", "The statement was not saved") from None


def _store(
    bank: Bank,
    layout: bs.Layout,
    reading: Reading,
    *,
    filename: str,
    digest: str,
    period: tuple[date, date],
    actor: User,
) -> BankStatement:
    saved = BankStatementLayout.objects.filter(bank=bank).first() or BankStatementLayout(bank=bank)
    chosen = dict(layout.columns)
    if saved.pk is None or (saved.columns, saved.date_order) != (chosen, str(layout.date_order)):
        saved.columns, saved.date_order = chosen, str(layout.date_order)
        saved.updated_by = actor
        saved.save()

    moved = [m for _, m in reading.movements]
    stored, pairs = _pair(bank, moved)

    # Rows that look exactly alike are numbered; the unique constraint refuses a repeat.
    alike: dict[tuple[Any, ...], int] = defaultdict(int)
    for d in stored:
        key = (d.booked_on, d.amount, d.reference_norm, d.detail_hash)
        alike[key] = max(alike[key], d.occurrence)
    fresh: list[BankDeposit] = []
    for movement, known in zip(moved, pairs, strict=True):
        if known is not None:
            continue
        detail = bs.detail_key(movement.description, movement.sender)
        detail_hash = hashlib.sha256(detail.encode()).hexdigest()
        key = (movement.booked_on, movement.amount, movement.reference_norm, detail_hash)
        alike[key] += 1
        fresh.append(
            BankDeposit(
                bank=bank,
                booked_on=movement.booked_on,
                amount=movement.amount,
                reference=movement.reference,
                reference_norm=movement.reference_norm,
                description=movement.description,
                sender=movement.sender,
                detail_hash=detail_hash,
                occurrence=alike[key],
            )
        )
    BankDeposit.objects.bulk_create(fresh, batch_size=500)
    statement = BankStatement.objects.create(
        bank=bank,
        original_filename=bs.clean_text(filename.replace("\\", "/").rsplit("/", 1)[-1], 255),
        file_sha256=digest,
        period_from=period[0],
        period_to=period[1],
        incoming_rows=len(moved),
        new_rows=len(fresh),
        outgoing_rows=reading.outgoing,
        unread_rows=[{"row_no": n, "code": c} for n, c in reading.unread],
        loaded_by=actor,
        loaded_at=timezone.now(),
    )
    added = iter(fresh)
    BankStatementRow.objects.bulk_create(
        [
            BankStatementRow(
                statement=statement,
                deposit=stored[known] if known is not None else next(added),
                row_no=number,
            )
            for (number, _), known in zip(reading.movements, pairs, strict=True)
        ],
        batch_size=1000,
    )
    return statement


def remove_statement(statement_id: int, *, actor: User, reason: str) -> BankStatement:
    """Take back a statement loaded for the wrong bank or read with the wrong columns.

    The deposits only this statement brought are deleted; those another statement also holds
    stay. Refused once one of its own deposits confirmed a payment.

    Raises:
        PermissionRequired: the actor lacks ``payments.bank_statements``.
        DomainError: ``REASON_REQUIRED``, ``BANK_STATEMENT_REMOVED``,
            ``BANK_STATEMENT_IN_USE`` (``payments``).
    """
    require_permission(actor, PERMISSION)
    text = reason.strip()
    if not text:
        raise DomainError("REASON_REQUIRED", "Say why the statement is removed")
    with transaction.atomic(), pghistory.context(user=actor.pk, reason=f"remove: {text}"):
        found = BankStatement.objects.get(pk=statement_id)
        Bank.objects.select_for_update().get(pk=found.bank_id)
        statement = BankStatement.objects.select_for_update().get(pk=statement_id)
        if statement.removed_at is not None:
            raise DomainError("BANK_STATEMENT_REMOVED", "This statement was already removed")
        mine = BankStatementRow.objects.filter(statement=statement)
        elsewhere = BankStatementRow.objects.exclude(statement=statement).filter(
            deposit__in=mine.values("deposit")
        )
        # Locked against a confirmation with one of them, which takes the same row lock.
        only_here = list(
            BankDeposit.objects.select_for_update()
            .filter(pk__in=mine.values("deposit"))
            .exclude(pk__in=elsewhere.values("deposit"))
            .order_by("id")
            .values_list("pk", flat=True)
        )
        used = BankMatch.objects.filter(deposit__in=only_here).count()
        if used:
            raise DomainError(
                "BANK_STATEMENT_IN_USE",
                "Payments were confirmed with this statement",
                payments=used,
            )
        mine.delete()
        BankDeposit.objects.filter(pk__in=only_here).delete()
        statement.removed_by = actor
        statement.removed_at = timezone.now()
        statement.remove_reason = text[:300]
        statement.save(update_fields=["removed_by", "removed_at", "remove_reason"])
    return statement


# --- matching --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BankMatching:
    """Every live claim and free deposit of one bank, graded."""

    result: bm.Matching
    payments: Mapping[int, Payment]
    coverage: bm.Coverage

    def outcome(self, payment_id: int) -> bm.Outcome:
        return self.result.outcomes.get(_claim_id(payment_id), bm.Outcome(bm.Grade.NONE))


def _claim_id(payment_id: int) -> str:
    return f"payment:{payment_id:012d}"


def claimed_day(payment: Payment) -> date:
    return payment.transfer_date or timezone.localdate(payment.created_at)


def coverage(bank: Bank) -> bm.Coverage:
    """The days the bank's loaded statements speak for."""
    live = BankStatement.objects.filter(bank=bank, removed_at__isnull=True)
    return bm.Coverage(
        tuple(
            (first, last, timezone.localdate(loaded))
            for first, last, loaded in live.values_list("period_from", "period_to", "loaded_at")
        )
    )


def _other_money(bank: Bank, since: date) -> list[bm.Claim]:
    """Deposits the center knows of that are no patient's transfer: a payer's transfer or
    cheque, and drawer cash paid into the bank. They are explained, not unclaimed, and never
    confirm a patient's payment."""
    from apps.claims.models import PayerPayment

    out = [
        bm.Claim(f"payer:{pk}", reference, amount, day, settled=True)
        for pk, reference, amount, day in PayerPayment.objects.filter(
            bank=bank, reversed_at__isnull=True, received_on__gte=since
        ).values_list("pk", "reference_norm", "amount", "received_on")
    ]
    handovers = CashHandover.objects.filter(
        destination=HandoverDestination.BANK_DEPOSIT,
        cancelled_at__isnull=True,
        handed_at__date__gte=since,
    ).exclude(bank_reference="")
    out += [
        bm.Claim(
            f"handover:{h.pk}",
            normalize_reference(h.bank_reference),
            h.amount,
            timezone.localdate(h.handed_at),
            settled=True,
        )
        for h in handovers
    ]
    return out


def bank_matching(bank: Bank) -> BankMatching:
    """Compare the bank's claimed transfers with its free deposits. Reads only."""
    covered = coverage(bank)
    deposits = [
        bm.Deposit(pk, reference, description, amount, day)
        for pk, reference, description, amount, day in BankDeposit.objects.filter(
            bank=bank, match__isnull=True
        ).values_list("pk", "reference_norm", "description", "amount", "booked_on")
    ]
    claimed = Payment.objects.filter(
        bank=bank, method__in=BANK_METHODS, reversal_of__isnull=True, bank_match__isnull=True
    )
    state = Q(verification=Verification.PENDING)
    others: list[bm.Claim] = []
    if covered.periods:
        since = min(p[0] for p in covered.periods) - _SETTLED_BEFORE
        state |= Q(verification=Verification.CONFIRMED) & (
            Q(transfer_date__gte=since)
            | Q(transfer_date__isnull=True, created_at__date__gte=since)  # older records
        )
        others = _other_money(bank, since)
    payments = {p.pk: p for p in claimed.filter(state)}
    claims = [
        bm.Claim(
            _claim_id(p.pk),
            p.reference_norm,
            p.amount,
            claimed_day(p),
            settled=p.verification == Verification.CONFIRMED,
        )
        for p in payments.values()
    ]
    return BankMatching(bm.match([*claims, *others], deposits), payments, covered)


# --- confirming ------------------------------------------------------------------------------


def confirm_with_deposit(
    payment_id: int,
    deposit_id: int,
    *,
    actor: User,
    note: str,
    only_exact: bool = False,
    matching: BankMatching | None = None,
) -> Payment:
    """Confirm a pending transfer with the deposit a person chose for it.

    The payment changes only through ``pay.confirm_transfer``. The deposit row is locked
    first and tied to the payment in the same transaction, so of two confirmations with one
    row the second is refused and its payment stays pending (the unique constraint on
    ``BankMatch.deposit`` is the backstop). ``only_exact`` is for selections: anything a
    person must look at is refused.

    Raises:
        PermissionRequired: the actor lacks ``payments.confirm_transfer`` or
            ``payments.bank_statements``.
        DomainError: ``BANK_DEPOSIT_USED``, ``BANK_DEPOSIT_NOT_A_MATCH``,
            ``BANK_DEPOSIT_AMOUNT_DIFFERS``, ``BANK_MATCH_NOT_EXACT``, and the refusals of
            ``pay.confirm_transfer``.
    """
    require_permission(actor, "payments.confirm_transfer")
    require_permission(actor, PERMISSION)
    used = DomainError("BANK_DEPOSIT_USED", "This deposit already confirmed another payment")
    if not note.strip():
        raise DomainError("REASON_REQUIRED", "Say what was checked")
    with transaction.atomic():
        deposit = BankDeposit.objects.select_for_update().get(pk=deposit_id)
        if BankMatch.objects.filter(deposit=deposit).exists():
            raise used
        payment = Payment.objects.get(pk=payment_id)
        if payment.verification != Verification.PENDING or payment.reversal_of_id is not None:
            raise DomainError("PAYMENT_NOT_PENDING", "Only a pending transfer can be confirmed")
        graded = matching or bank_matching(Bank.objects.get(pk=deposit.bank_id))
        outcome = graded.outcome(payment_id)
        if payment.bank_id != deposit.bank_id or deposit_id not in outcome.deposits:
            raise DomainError(
                "BANK_DEPOSIT_NOT_A_MATCH", "This deposit does not fit this payment any more"
            )
        if payment.amount != deposit.amount:
            raise DomainError(
                "BANK_DEPOSIT_AMOUNT_DIFFERS",
                "The bank received another amount than the payment records",
                payment=str(payment.amount),
                deposit=str(deposit.amount),
            )
        if only_exact and outcome.grade is not bm.Grade.EXACT:
            raise DomainError(
                "BANK_MATCH_NOT_EXACT",
                "This match needs a person's choice",
                grade=str(outcome.grade),
            )
        row = deposit.rows.order_by("statement_id").first()
        where = f" [statement {row.statement_id}, row {row.row_no}]" if row else ""
        confirmed = pay.confirm_transfer(payment, actor=actor, note=f"{note.strip()}{where}")
        try:
            with transaction.atomic():
                BankMatch.objects.create(
                    payment=confirmed, deposit=deposit, grade=str(outcome.grade), created_by=actor
                )
        except IntegrityError:
            raise used from None
    return confirmed


@dataclass(frozen=True, slots=True)
class Selected:
    payment_id: int
    #: None when confirmed, else the code of the refusal.
    code: str | None


def confirm_selection(
    pairs: Sequence[tuple[int, int]], *, actor: User, note: str
) -> list[Selected]:
    """Confirm the exact matches a person ticked, one by one: each is its own transaction and
    its own audit entry, and a refusal leaves the others done.

    Raises:
        PermissionRequired: as :func:`confirm_with_deposit`.
        DomainError: ``BANK_SELECTION_INVALID`` (empty, over the limit or repeated payments),
            ``REASON_REQUIRED``.
    """
    require_permission(actor, "payments.confirm_transfer")
    require_permission(actor, PERMISSION)
    if not note.strip():
        raise DomainError("REASON_REQUIRED", "Say what was checked")
    counts = Counter(p for p, _ in pairs)
    if not pairs or len(pairs) > MAX_SELECTION or max(counts.values()) > 1:
        raise DomainError(
            "BANK_SELECTION_INVALID", "Choose the payments to confirm", limit=MAX_SELECTION
        )
    # Graded once for the selection; each pair is still checked under its own row locks (free
    # deposit, pending payment, amount).
    home = dict(
        BankDeposit.objects.filter(pk__in=[d for _, d in pairs]).values_list("pk", "bank_id")
    )
    graded = {b.pk: bank_matching(b) for b in Bank.objects.filter(pk__in=set(home.values()))}
    results: list[Selected] = []
    for payment_id, deposit_id in pairs:
        if deposit_id not in home:
            results.append(Selected(payment_id, "BANK_DEPOSIT_NOT_A_MATCH"))
            continue
        try:
            confirm_with_deposit(
                payment_id,
                deposit_id,
                actor=actor,
                note=note,
                only_exact=True,
                matching=graded[home[deposit_id]],
            )
            results.append(Selected(payment_id, None))
        except (Payment.DoesNotExist, BankDeposit.DoesNotExist):
            results.append(Selected(payment_id, "BANK_DEPOSIT_NOT_A_MATCH"))
        except DomainError as exc:
            results.append(Selected(payment_id, exc.code))
    return results
