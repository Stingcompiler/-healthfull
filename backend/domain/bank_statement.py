"""Reading a bank's account statement without the database (FEATURES 6.10, ADR 0034).

Nothing here knows any bank's format. A :class:`Layout` says which column holds what, chosen
by a person and saved per bank; the functions below turn cells into movements or say why they
could not. The rule everywhere: **never guess**. A cell that can be read two ways makes its
row ``unread``, with a code, and the person sees it.

* Columns are named by their header text (:func:`column_names`), so an extra column in the
  next file does not shift the mapping. The header row may sit below a title block.
* Amounts: thousands separators, Arabic-Indic digits, a sign, brackets, ``CR``/``DR`` marks;
  separate credit and debit columns, or one signed amount (with an optional column that says
  which way the money went). Money **into** the account is ``incoming``; the rest is
  ``outgoing`` and is only counted.
* Dates: real Excel dates, or text with an explicit day-first or month-first choice.
* References: a number Excel stored with more than 15 digits, or wrote as ``1.2E+15``, has
  lost digits; it is kept for the eye (``reference_damaged``) and never used to match.
* :func:`pair_with_known` recognises deposits that an earlier statement already brought, and
  keeps two genuine deposits that look the same.

Error codes: ``BANK_STATEMENT_LAYOUT_INVALID``, ``BANK_STATEMENT_COLUMNS_MISSING``,
``BANK_STATEMENT_PERIOD_INVALID``.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any, Final

from domain import sheet
from domain.errors import DomainError
from domain.payments import normalize_reference

__all__ = [
    "MAX_PERIOD_DAYS",
    "ROLES",
    "DateOrder",
    "KnownDeposit",
    "Layout",
    "Movement",
    "ParsedRow",
    "RowKind",
    "UnreadCode",
    "check_period",
    "clean_text",
    "column_names",
    "detail_key",
    "detect_date_order",
    "find_header",
    "match_key",
    "pair_with_known",
    "parse_amount",
    "parse_date",
    "parse_row",
    "read_reference",
    "suggest_columns",
    "suggest_header",
    "validate_layout",
]

#: What a column can hold. ``credit``/``debit`` or ``amount`` (with ``direction``).
ROLES: Final = (
    "date",
    "credit",
    "debit",
    "amount",
    "direction",
    "reference",
    "description",
    "sender",
)
#: A statement longer than this is a wrong year, not a statement.
MAX_PERIOD_DAYS: Final = 400
#: Excel keeps 15 significant digits: a longer number lost its last ones.
_EXCEL_DIGITS: Final = 15
_MAX_AMOUNT: Final = Decimal(10) ** 12
_CENT: Final = Decimal("0.01")
_LONGEST_CELL: Final = 1000

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬−–", "01234567890123456789.,--")
_ARABIC_FOLD = str.maketrans("أإآٱةىئؤ", "ااااهييو")


class DateOrder(StrEnum):
    """How the bank writes ``03/04/2026``. Chosen by a person, never assumed."""

    DAY_FIRST = "dmy"
    MONTH_FIRST = "mdy"


class RowKind(StrEnum):
    INCOMING = "incoming"
    OUTGOING = "outgoing"
    #: Holds an amount or a date that could not be read; may be a deposit.
    UNREAD = "unread"
    #: Blank, a repeated header, an opening balance: no movement.
    IGNORED = "ignored"


class UnreadCode(StrEnum):
    NO_DATE = "NO_DATE"
    DATE_UNREADABLE = "DATE_UNREADABLE"
    DATE_IN_FUTURE = "DATE_IN_FUTURE"
    AMOUNT_UNREADABLE = "AMOUNT_UNREADABLE"
    BOTH_WAYS = "BOTH_WAYS"
    DIRECTION_UNREADABLE = "DIRECTION_UNREADABLE"
    FORMULA = "FORMULA"


# --- text ------------------------------------------------------------------------------------

_AS_TEXT_FORMULA = re.compile(r'^="([^"]*)"$')


def clean_text(value: Any, limit: int = _LONGEST_CELL) -> str:
    """A cell as one line of printable text (no control or direction marks), at most ``limit``."""
    raw = sheet.text(value)[: limit * 2]
    unwrapped = _AS_TEXT_FORMULA.match(raw)
    if unwrapped:  # ="00123": how some CSV files keep leading zeros; the text, never a formula
        raw = unwrapped.group(1)
    visible = "".join(ch if ch.isprintable() else " " if ch.isspace() else "" for ch in raw)
    return " ".join(visible.split())[:limit]


def _is_formula(value: Any) -> bool:
    if isinstance(value, str) and _AS_TEXT_FORMULA.match(value.strip()):
        return False
    return sheet.is_formula(value)


def _label_key(value: str) -> str:
    """Header text for comparison: case, spacing, punctuation and Arabic spelling folded."""
    folded = unicodedata.normalize("NFKC", value).translate(_DIGITS).casefold()
    folded = folded.translate(_ARABIC_FOLD)
    return "".join(ch for ch in folded if ch.isalnum() and ch != "ـ")


# --- layout ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Layout:
    """Which column of a bank's statement holds what (role -> column name)."""

    columns: Mapping[str, str]
    date_order: DateOrder

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self.columns[role] for role in ROLES if role in self.columns)


def validate_layout(columns: Mapping[str, str], date_order: str) -> Layout:
    """A usable layout, or ``BANK_STATEMENT_LAYOUT_INVALID`` with ``details.problem``."""

    def refuse(problem: str) -> DomainError:
        return DomainError(
            "BANK_STATEMENT_LAYOUT_INVALID",
            "The columns chosen cannot be read as a statement",
            problem=problem,
        )

    chosen = {role: clean_text(columns.get(role, ""), 100) for role in ROLES}
    chosen = {role: name for role, name in chosen.items() if name}
    if "date" not in chosen:
        raise refuse("date_missing")
    if "credit" in chosen and "amount" in chosen:
        raise refuse("amount_twice")
    if "credit" not in chosen and "amount" not in chosen:
        raise refuse("amount_missing")
    if "debit" in chosen and "amount" in chosen:
        raise refuse("amount_twice")
    if "direction" in chosen and "amount" not in chosen:
        raise refuse("direction_without_amount")
    if len({_name_key(name) for name in chosen.values()}) != len(chosen):
        raise refuse("column_twice")
    try:
        order = DateOrder(date_order)
    except ValueError:
        raise refuse("date_order_missing") from None
    return Layout(chosen, order)


def column_names(cells: Sequence[Any]) -> list[str]:
    """One name per column of a header row: its text, ``"Amount (2)"`` for a repeated header,
    ``"#3"`` for a blank one (some banks leave a used column without a title)."""
    last = max((i for i, c in enumerate(cells) if clean_text(c)), default=-1)
    names: list[str] = []
    seen: dict[str, int] = {}
    for position, cell in enumerate(cells[: last + 1], start=1):
        label = clean_text(cell, 80)
        if not label:
            names.append(f"#{position}")
            continue
        key = _label_key(label) or label
        seen[key] = seen.get(key, 0) + 1
        names.append(label if seen[key] == 1 else f"{label} ({seen[key]})")
    return names


_REPEAT = re.compile(r" \(\d+\)$")


def _name_key(name: str) -> str:
    return name if name.startswith("#") else (_label_key(name) or name)


def _positions(names: Sequence[str], layout: Layout) -> dict[str, int]:
    """Role to column position; a role whose column is not in ``names`` is left out."""
    index: dict[str, int] = {}
    for position, name in enumerate(names):
        index.setdefault(_name_key(name), position)
    return {
        role: index[_name_key(name)]
        for role, name in layout.columns.items()
        if _name_key(name) in index
    }


def find_header(rows: Sequence[Sequence[Any]], layout: Layout) -> tuple[int, dict[str, int]]:
    """Index of the first row that names every column of ``layout``, with their positions.

    Raises:
        DomainError: ``BANK_STATEMENT_COLUMNS_MISSING`` with the names no row has together.
    """
    best: dict[str, int] = {}
    for index, cells in enumerate(rows):
        found = _positions(column_names(cells), layout)
        if len(found) == len(layout.columns):
            return index, found
        if len(found) > len(best):
            best = found
    missing = [layout.columns[r] for r in ROLES if r in layout.columns and r not in best]
    raise DomainError(
        "BANK_STATEMENT_COLUMNS_MISSING",
        "The file does not have the columns chosen for this bank",
        missing=missing,
    )


#: Everyday words for each role, in English and Arabic. Only to pre-fill the form: they come
#: from no bank's documentation, and a person checks the choice before anything is loaded.
_WORDS: Final[dict[str, tuple[str, ...]]] = {
    "date": (
        "date", "transaction date", "trans date", "posting date", "value date", "txn date",
        "التاريخ", "تاريخ", "تاريخ العملية", "تاريخ الحركة", "تاريخ المعاملة", "تاريخ القيد",
    ),
    "credit": (
        "credit", "credit amount", "deposit", "deposits", "money in", "paid in", "cr",
        "دائن", "الدائن", "ايداع", "الايداع", "الايداعات", "وارد", "الوارد", "له",
    ),
    "debit": (
        "debit", "debit amount", "withdrawal", "withdrawals", "money out", "paid out", "dr",
        "مدين", "المدين", "سحب", "السحب", "السحوبات", "صادر", "الصادر", "منصرف", "عليه",
    ),
    "amount": ("amount", "transaction amount", "المبلغ", "مبلغ", "مبلغ العملية", "القيمة"),
    "direction": (
        "cr/dr", "dr/cr", "debit/credit", "credit/debit", "direction",
        "دائن/مدين", "مدين/دائن",
    ),
    "reference": (
        "reference", "ref", "ref no", "reference no", "reference number", "transaction id",
        "transaction no", "transaction reference", "txn id",
        "المرجع", "الرقم المرجعي", "رقم المرجع", "رقم العملية", "رقم المعاملة", "رقم الحركة",
    ),
    "description": (
        "description", "details", "narration", "narrative", "particulars", "remarks",
        "البيان", "بيان", "الوصف", "التفاصيل", "تفاصيل", "الشرح", "ملاحظات",
    ),
    "sender": (
        "sender", "sender name", "from", "from account name", "name", "beneficiary",
        "المرسل", "اسم المرسل", "المحول", "اسم المحول", "الاسم", "من حساب",
    ),
}  # fmt: skip
_ROLE_OF_WORD: Final = {_label_key(word): role for role, words in _WORDS.items() for word in words}


def suggest_columns(names: Sequence[str]) -> dict[str, str]:
    """A first guess at each role from the header words (the first match of a role wins)."""
    found: dict[str, str] = {}
    for name in names:
        role = _ROLE_OF_WORD.get(_label_key(name))
        if role is not None and role not in found:
            found[role] = name
    if "credit" in found:
        found.pop("amount", None)
        found.pop("direction", None)
    else:
        found.pop("debit", None)
        if "amount" not in found:
            found.pop("direction", None)
    return found


def suggest_header(rows: Sequence[Sequence[Any]]) -> int | None:
    """Index of the likely header row: most known words, else the first row with 3 texts."""
    best, score = None, 1
    for index, cells in enumerate(rows):
        hits = len(suggest_columns(column_names(cells)))
        if hits > score:
            best, score = index, hits
    if best is not None:
        return best
    for index, cells in enumerate(rows):
        if sum(1 for c in cells if isinstance(c, str) and clean_text(c)) >= 3:
            return index
    return None


# --- amounts ---------------------------------------------------------------------------------

_CURRENCY = re.compile(r"(?i)\b(?:sdg|sdp)\b|ج\s*\.\s*س\s*\.?|جنيه(?:\s+سوداني)?")
_IN_WORDS = ("cr", "c", "credit", "in", "deposit", "دائن", "إيداع", "الإيداع", "وارد", "له")
_OUT_WORDS = ("dr", "d", "debit", "out", "withdrawal", "مدين", "سحب", "السحب", "صادر", "خصم")
_MARK_IN: Final = frozenset(_label_key(word) for word in _IN_WORDS)
_MARK_OUT: Final = frozenset(_label_key(word) for word in (*_OUT_WORDS, "عليه"))
_MARKED = re.compile(r"^(.*?[\d)])\s*([^\W\d_]+)\.?$|^([^\W\d_]+)\.?\s*([(\d+-].*)$")
_PLAIN = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,3}(?: \d{3})+)(?:\.\d{1,2})?|\.\d{1,2}")


def _direction(word: str) -> int:
    """+1 money in, -1 money out, 0 not a direction word."""
    key = _label_key(word)
    return 1 if key in _MARK_IN else -1 if key in _MARK_OUT else 0


def parse_amount(value: Any) -> tuple[Decimal, int] | None:
    """``(signed amount, mark)`` of a cell, None when it is empty or a dash.

    ``mark`` is +1 for ``CR`` / ``دائن``, -1 for ``DR`` / ``مدين``, else 0. ``12,50`` and
    ``1.234`` raise ``ValueError``: they mean different amounts in different places.
    """
    if value is None or isinstance(value, bool | date) or _is_formula(value):
        if value is None:
            return None
        raise ValueError("not an amount")
    if isinstance(value, int | float | Decimal):
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        if not number.is_finite():
            raise ValueError("not an amount")
        rounded = number.quantize(_CENT, ROUND_HALF_UP) if abs(number) < _MAX_AMOUNT else number
        if abs(number - rounded) > Decimal("0.000001"):  # binary noise of a sum, no more
            raise ValueError("more than two decimals")
        return _within(rounded), 0
    raw = _CURRENCY.sub(" ", clean_text(value).translate(_DIGITS)).strip()
    if raw in {"", "-", "--"}:
        return None
    mark = 0
    marked = _MARKED.match(raw)
    if marked:
        word = marked.group(2) or marked.group(3)
        raw = (marked.group(1) or marked.group(4)).strip()
        mark = _direction(word)
        if mark == 0:
            raise ValueError("unknown word beside an amount")
    negative = False
    if raw.startswith("(") and raw.endswith(")"):
        raw, negative = raw[1:-1].strip(), True
    elif raw.startswith(("-", "+")):
        raw, negative = raw[1:].strip(), raw[0] == "-"
    elif raw.endswith("-"):
        raw, negative = raw[:-1].strip(), True
    if not _PLAIN.fullmatch(raw):
        raise ValueError("not an amount")
    number = _within(Decimal(raw.replace(",", "").replace(" ", ""))).quantize(_CENT)
    return (-number if negative else number), mark


def _within(number: Decimal) -> Decimal:
    if abs(number) >= _MAX_AMOUNT:
        raise ValueError("amount too large")
    return number


# --- dates -----------------------------------------------------------------------------------

_MONTHS: Final[dict[str, int]] = {
    _label_key(name): number
    for number, names in enumerate(
        (
            ("jan", "january", "يناير"),
            ("feb", "february", "فبراير"),
            ("mar", "march", "مارس"),
            ("apr", "april", "أبريل", "ابريل"),
            ("may", "مايو"),
            ("jun", "june", "يونيو", "يونيه"),
            ("jul", "july", "يوليو", "يوليه"),
            ("aug", "august", "أغسطس"),
            ("sep", "sept", "september", "سبتمبر"),
            ("oct", "october", "أكتوبر"),
            ("nov", "november", "نوفمبر"),
            ("dec", "december", "ديسمبر"),
        ),
        start=1,
    )
    for name in names
}
_TIME = re.compile(r"[\sT,]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:am|pm|ص|م)?$", re.IGNORECASE)
_THREE = re.compile(r"(\d{1,4})\s*[-/.\s]\s*(\d{1,2})\s*[-/.\s]\s*(\d{1,4})")
_NAMED = re.compile(r"(\d{1,2})[-/.\s,]*([^\W\d_]+)[-/.\s,]*(\d{4}|\d{2})")
_NAMED_FIRST = re.compile(r"([^\W\d_]+)[-/.\s,]*(\d{1,2})[-/.\s,]+(\d{4})")


def _year(text: str) -> int:
    if len(text) == 2:
        return 2000 + int(text)
    if len(text) != 4 or not 2000 <= int(text) <= 2199:
        raise ValueError("not a year")
    return int(text)


def _date_text(value: Any) -> str:
    return _TIME.sub("", clean_text(value).translate(_DIGITS)).strip()


def parse_date(value: Any, order: DateOrder) -> date | None:
    """The calendar day of a cell, None when empty. Raises ``ValueError``.

    A real Excel date is taken as it is; a year written first is year-month-day whatever
    ``order`` says; anything else follows ``order``.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        if not 2000 <= value.year <= 2199:
            raise ValueError("not a year")
        return value
    if isinstance(value, bool | int | float) or _is_formula(value):
        raise ValueError("not a date")
    raw = _date_text(value)
    if not raw:
        return None
    parts = _THREE.fullmatch(raw)
    if parts:
        first, second, third = parts.groups()
        if len(first) == 4:
            return date(_year(first), int(second), int(third))
        if len(first) > 2:
            raise ValueError("not a date")
        day, month = (first, second) if order is DateOrder.DAY_FIRST else (second, first)
        return date(_year(third), int(month), int(day))
    named = _NAMED.fullmatch(raw)
    if named:
        return date(_year(named.group(3)), _month(named.group(2)), int(named.group(1)))
    named = _NAMED_FIRST.fullmatch(raw)
    if named:
        return date(_year(named.group(3)), _month(named.group(1)), int(named.group(2)))
    raise ValueError("not a date")


def _month(word: str) -> int:
    month = _MONTHS.get(_label_key(word))
    if month is None:
        raise ValueError("not a month")
    return month


def detect_date_order(values: Iterable[Any]) -> DateOrder | None:
    """The order the file proves (a part over 12), None when it proves neither or both."""
    proven: set[DateOrder] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        parts = _THREE.fullmatch(_date_text(value))
        if parts is None or len(parts.group(1)) > 2:
            continue
        first, second = int(parts.group(1)), int(parts.group(2))
        if first > 12 >= second:
            proven.add(DateOrder.DAY_FIRST)
        elif second > 12 >= first:
            proven.add(DateOrder.MONTH_FIRST)
    return proven.pop() if len(proven) == 1 else None


# --- references ------------------------------------------------------------------------------

_SCIENTIFIC = re.compile(r"(\d(?:\.\d+)?)[eE]\+(\d{1,3})")
_WHOLE_FLOAT = re.compile(r"(\d+)\.0+")


def read_reference(value: Any) -> tuple[str, bool]:
    """``(text, damaged)`` of a reference cell.

    ``damaged`` means digits were lost before the file reached us (Excel keeps 15), or Excel
    turned the reference into a date: the text is shown and never matched.
    """
    if value is None or isinstance(value, bool) or value is sheet.FORMULA:
        return "", False
    if isinstance(value, date):
        return clean_text(value, 100), True
    if isinstance(value, int | float | Decimal):
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        if not number.is_finite():
            return "", False
        text = f"{number:f}"
        whole = _WHOLE_FLOAT.fullmatch(text)
        return (whole.group(1) if whole else text)[:100], abs(number) >= 10**_EXCEL_DIGITS
    text = clean_text(value, 100)
    plain = text.translate(_DIGITS)
    whole = _WHOLE_FLOAT.fullmatch(plain)
    if whole:
        return whole.group(1), False
    short = _SCIENTIFIC.fullmatch(plain)
    if short:
        mantissa, power = short.group(1), int(short.group(2))
        known = len(mantissa.replace(".", ""))
        if known < power + 1 or power + 1 > _EXCEL_DIGITS:
            return text, True
        return f"{Decimal(plain):f}", False
    return text, False


def match_key(reference_norm: str) -> str:
    """How two references compare: normalized, and without the leading zeros of a number
    (Excel drops them). Empty when nothing is left to compare."""
    if re.fullmatch(r"[0-9]+", reference_norm):
        return reference_norm.lstrip("0")
    return reference_norm


# --- rows ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Movement:
    """Money that came into the account."""

    booked_on: date
    amount: Decimal
    reference: str = ""
    reference_damaged: bool = False
    description: str = ""
    sender: str = ""

    @property
    def reference_norm(self) -> str:
        return "" if self.reference_damaged else normalize_reference(self.reference)[:200]


@dataclass(frozen=True, slots=True)
class ParsedRow:
    kind: RowKind
    booked_on: date | None = None
    movement: Movement | None = None
    unread: UnreadCode | None = None


_IGNORED = ParsedRow(RowKind.IGNORED)


def _unread(code: UnreadCode) -> ParsedRow:
    return ParsedRow(RowKind.UNREAD, unread=code)


def _signed(cells: Mapping[str, Any]) -> Decimal | UnreadCode | None:
    """The movement of a row as a signed amount, None when the row moves nothing."""
    try:
        if "amount" in cells:
            single = parse_amount(cells["amount"])
            if single is None or single[0] == 0:
                return None
            value, mark = single
            if "direction" in cells:
                word = clean_text(cells["direction"])
                said = _direction(word)
                if said == 0 or (mark and mark != said):
                    return UnreadCode.DIRECTION_UNREADABLE
                mark = said
            return -abs(value) if mark < 0 or value < 0 else value
        credit = parse_amount(cells.get("credit"))
        debit = parse_amount(cells.get("debit"))
    except ValueError:
        return UnreadCode.AMOUNT_UNREADABLE
    has_credit = credit is not None and credit[0] != 0
    has_debit = debit is not None and debit[0] != 0
    if has_credit and has_debit:
        return UnreadCode.BOTH_WAYS
    if credit is not None and has_credit:
        value, mark = credit
        return -abs(value) if mark < 0 or value < 0 else value
    if debit is not None and has_debit:
        return -abs(debit[0])
    return None


def parse_row(cells: Mapping[str, Any], layout: Layout, *, today: date) -> ParsedRow:
    """One row (role to cell) under the header, read with ``layout``."""
    if all(not clean_text(v) and v is not sheet.FORMULA for v in cells.values()):
        return _IGNORED
    if all(
        _name_key(clean_text(v, 80)) == _name_key(_REPEAT.sub("", layout.columns[role]))
        for role, v in cells.items()
        if clean_text(v)
    ):
        return _IGNORED  # the header again, at the top of a printed page
    if any(_is_formula(cells.get(r)) for r in ("date", "credit", "debit", "amount", "direction")):
        return _unread(UnreadCode.FORMULA)
    signed = _signed(cells)
    if signed is None:
        return _IGNORED
    if isinstance(signed, UnreadCode):
        return _unread(signed)
    try:
        day = parse_date(cells.get("date"), layout.date_order)
    except ValueError:
        return _unread(UnreadCode.DATE_UNREADABLE)
    if day is None:
        return _unread(UnreadCode.NO_DATE)
    if day > today:
        return _unread(UnreadCode.DATE_IN_FUTURE)
    if signed < 0:
        return ParsedRow(RowKind.OUTGOING, day)
    reference, damaged = read_reference(cells.get("reference"))
    return ParsedRow(
        RowKind.INCOMING,
        day,
        Movement(
            booked_on=day,
            amount=signed,
            reference=reference,
            reference_damaged=damaged,
            description=clean_text(cells.get("description"), 500),
            sender=clean_text(cells.get("sender"), 200),
        ),
    )


def check_period(first: date, last: date, days: Iterable[date], *, today: date) -> None:
    """The period the person says the statement covers holds every movement and is not ahead
    of today (``BANK_STATEMENT_PERIOD_INVALID``)."""
    moved = list(days)
    if (
        first > last
        or last > today
        or last - first > timedelta(days=MAX_PERIOD_DAYS)
        or (moved and (min(moved) < first or max(moved) > last))
    ):
        raise DomainError(
            "BANK_STATEMENT_PERIOD_INVALID",
            "The period must hold every movement in the file and end today at the latest",
            first=min(moved).isoformat() if moved else "",
            last=max(moved).isoformat() if moved else "",
        )


# --- the same deposit in two statements ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class KnownDeposit:
    """What tells deposits apart: day, amount, reference, and the folded description."""

    booked_on: date
    amount: Decimal
    reference_norm: str
    detail: str


def detail_key(description: str, sender: str) -> str:
    """Description and sender for comparison: letters and digits only, so the same line saved
    as CSV and as Excel reads the same."""
    return _label_key(f"{description} {sender}")


def pair_with_known(
    known: Sequence[KnownDeposit], incoming: Sequence[KnownDeposit]
) -> list[int | None]:
    """For each incoming row, the index of the known deposit it repeats, or None if new.

    Rows are compared within one day and amount, and each known deposit answers for **one**
    row: two genuine deposits that look the same are two rows in the file, so both are kept,
    and loading the file again finds both. Two references that differ are two deposits; where
    a reference is missing on one side, the description decides.
    """
    groups: dict[tuple[date, Decimal], list[int]] = defaultdict(list)
    for index, k in enumerate(known):
        groups[(k.booked_on, k.amount)].append(index)
    answer: list[int | None] = [None] * len(incoming)
    free = set(range(len(known)))

    def same(k: KnownDeposit, row: KnownDeposit, step: int) -> bool:
        a, b = match_key(k.reference_norm), match_key(row.reference_norm)
        if step == 0:
            return a == b and k.detail == row.detail
        if step == 1:
            return bool(a) and a == b
        return not (a and b) and (k.detail == row.detail or not (k.detail and row.detail))

    for step in range(3):
        for position, row in enumerate(incoming):
            if answer[position] is not None:
                continue
            for index in groups.get((row.booked_on, row.amount), ()):
                if index in free and same(known[index], row, step):
                    answer[position] = index
                    free.discard(index)
                    break
    return answer
