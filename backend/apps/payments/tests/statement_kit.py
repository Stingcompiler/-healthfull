"""Invented statement files and claimed transfers for the bank statement tests (ADR 0034).

The layouts exercise the reader; none of them is a real bank's.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from apps.core.models import User
from apps.payments import services as pay
from apps.payments import statements
from apps.payments.models import Bank, BankStatement, Payment
from apps.payments.tests import fin

HEADER = ["Date", "Details", "Ref", "Debit", "Credit", "Balance"]
COLUMNS = {
    "date": "Date",
    "description": "Details",
    "reference": "Ref",
    "debit": "Debit",
    "credit": "Credit",
}
#: The clock of the tests: the day the files are loaded.
FIRST, LAST = date(2026, 6, 1), date(2026, 6, 10)


def as_csv(
    rows: Sequence[Sequence[Any]], *, encoding: str = "utf-8", delimiter: str = ","
) -> bytes:
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter).writerows(rows)
    return out.getvalue().encode(encoding)


def as_xlsx(rows: Sequence[Sequence[Any]]) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active or book.create_sheet()
    for row in rows:
        sheet.append(list(row))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def row(
    day: str = "05/06/2026",
    ref: Any = "FT100001",
    credit: Any = "15,000.00",
    text: str = "Transfer",
) -> list[Any]:
    """An incoming row under :data:`HEADER`."""
    return [day, text, ref, "", credit, "1"]


def bok() -> Bank:
    return Bank.objects.get(code="BOK")


def load(
    actor: User,
    *rows: Sequence[Any],
    bank: Bank | None = None,
    period: tuple[date, date] = (FIRST, LAST),
    columns: dict[str, str] | None = None,
    date_order: str = "dmy",
    content: bytes | None = None,
    filename: str = "june.csv",
) -> BankStatement:
    return statements.load_statement(
        bank or bok(),
        filename=filename,
        content=content if content is not None else as_csv([HEADER, *rows]),
        columns=columns or COLUMNS,
        date_order=date_order,
        period_from=period[0],
        period_to=period[1],
        actor=actor,
    )


def transfer(
    cashier: User,
    ref: str = "FT100001",
    amount: str = "15000",
    on: date = date(2026, 6, 5),
    *,
    bank: Bank | None = None,
    method: str = "bank_transfer",
    **more: Any,
) -> Payment:
    """A claimed transfer in the cashier's open shift, left as patient credit."""
    shift = pay.current_shift(cashier) or pay.open_shift(cashier, Decimal(0))
    return pay.record_payment(
        shift,
        fin.patient(),
        method,
        Decimal(amount),
        actor=cashier,
        bank=bank or bok(),
        reference=ref,
        transfer_date=on,
        **more,
    )
