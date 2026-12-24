"""Shared schema building blocks for every app (ARCHITECTURE 4.3, 4.9).

* Field factories: money (``DecimalField(14, 2)``), quantities (``DecimalField(14, 3)``) and
  unit costs (``DecimalField(16, 4)``). Never floats.
* SQL functions for search normalization (installed by ``core.0005``) and the matching
  ``Func`` expressions, so generated columns, indexes and queries normalize the same way.
* Trigger factories for the immutability rules: append-only tables, rows frozen by a
  status, and "no new money rows on a closed shift". Every trigger raises
  ``<CODE>: <message>`` so a violation is recognizable in logs and tests.
* ``choice_check`` builds a ``CheckConstraint`` that keeps an enum column inside its
  ``TextChoices``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pghistory
import pgtrigger
from django.db import models

ZERO = Decimal("0.00")

#: The center's time zone as a literal, so SQL in constraints and triggers (and their
#: migrations) never depends on the settings of the machine that generates it. The database
#: session runs in UTC, so SQL that needs the center's day must name the zone. Tests keep it
#: equal to ``settings.TIME_ZONE``.
CENTER_TIME_ZONE = "Africa/Khartoum"

# --- Field factories ---------------------------------------------------------------------


def money_field(**kwargs: Any) -> models.DecimalField[Any, Any]:
    """Money in SDG: ``Decimal`` with 2 places (ARCHITECTURE 4.3)."""
    kwargs.setdefault("max_digits", 14)
    kwargs.setdefault("decimal_places", 2)
    return models.DecimalField(**kwargs)


def quantity_field(**kwargs: Any) -> models.DecimalField[Any, Any]:
    """Quantities (service units, stock in base units): ``Decimal`` with 3 places."""
    kwargs.setdefault("max_digits", 14)
    kwargs.setdefault("decimal_places", 3)
    return models.DecimalField(**kwargs)


def cost_field(**kwargs: Any) -> models.DecimalField[Any, Any]:
    """Unit cost per base unit (stock valuation only, never invoiced): 4 places."""
    kwargs.setdefault("max_digits", 16)
    kwargs.setdefault("decimal_places", 4)
    return models.DecimalField(**kwargs)


def percent_field(**kwargs: Any) -> models.DecimalField[Any, Any]:
    """A percentage 0-100 with 2 places."""
    kwargs.setdefault("max_digits", 5)
    kwargs.setdefault("decimal_places", 2)
    return models.DecimalField(**kwargs)


# --- Constraints -------------------------------------------------------------------------


def violated_constraint(exc: BaseException) -> str | None:
    """The name of the constraint an ``IntegrityError`` reports (psycopg's diagnostics), so a
    service can turn its own backstop (for example an exclusion constraint, SQLSTATE 23P01)
    into a specific domain error instead of the generic ``409 CONFLICT``."""
    cause = exc.__cause__ or exc
    diag = getattr(cause, "diag", None)
    name = getattr(diag, "constraint_name", None)
    return str(name) if name else None


def choice_check(
    field: str, choices: type[models.TextChoices], name: str
) -> models.CheckConstraint:
    """``CHECK (field IN (...))`` for a ``TextChoices`` column."""
    return models.CheckConstraint(
        condition=models.Q(**{f"{field}__in": list(choices.values)}), name=name
    )


class CenterDate(models.Func):
    """The center's calendar day of a moment, usable in constraints."""

    template = f"(%(expressions)s AT TIME ZONE '{CENTER_TIME_ZONE}')::date"
    output_field = models.DateField()


class CenterTime(models.Func):
    """The center's wall-clock time of a moment, usable in constraints."""

    template = f"(%(expressions)s AT TIME ZONE '{CENTER_TIME_ZONE}')::time"
    output_field = models.TimeField()


class DayRange(models.Func):
    """``daterange(first, last, '[]')``: the days from ``first`` through ``last``, both included
    (no last day: no end). For exclusion constraints over dated rows."""

    function = "DATERANGE"
    template = "%(function)s(%(expressions)s, '[]')"


# --- History -----------------------------------------------------------------------------


def track_history(*, exclude: list[str] | None = None) -> Any:
    """``pghistory.track`` with insert, update and delete snapshots (mutable models)."""
    kwargs: dict[str, Any] = {}
    if exclude:
        kwargs["exclude"] = exclude
    return pghistory.track(
        pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent(), **kwargs
    )


# --- Search normalization (SQL functions from migration core.0005) ----------------------


class NormalizeText(models.Func):
    """``hs_normalize_text(text)``: lower case, Arabic letter variants folded, diacritics and
    tatweel removed, whitespace collapsed. IMMUTABLE, usable in indexes and generated columns.
    """

    function = "hs_normalize_text"
    output_field = models.TextField()


class NormalizePhone(models.Func):
    """``hs_normalize_phone(text)``: digits only (Arabic-Indic digits mapped to 0-9), with a
    Sudan country prefix (``+249`` / ``00249``) folded to the national ``0`` prefix.
    """

    function = "hs_normalize_phone"
    output_field = models.TextField()


class NormalizeReference(models.Func):
    """``hs_normalize_reference(text)``: upper-case letters and digits only, so ``ft-12 3``
    and ``FT123`` are the same bank reference.
    """

    function = "hs_normalize_reference"
    output_field = models.TextField()


# --- Triggers ----------------------------------------------------------------------------


def _raise(code: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION '{code}: {message} (table %, operation %)', TG_TABLE_NAME, TG_OP; "
        "RETURN NULL;"
    )


def append_only(name: str = "append_only") -> pgtrigger.Trigger:
    """Rows can be inserted, never updated or deleted (ledger-style tables)."""
    return pgtrigger.Trigger(
        name=name,
        when=pgtrigger.Before,
        operation=pgtrigger.Update | pgtrigger.Delete,
        func=_raise("APPEND_ONLY", "rows are append-only"),
    )


def protect_when(
    name: str,
    *,
    code: str,
    message: str,
    condition: pgtrigger.Condition | None = None,
    operation: pgtrigger.Operation | None = None,
) -> pgtrigger.Trigger:
    """Refuse UPDATE/DELETE (or ``operation``) of rows matching ``condition`` (all rows when
    ``condition`` is None)."""
    return pgtrigger.Trigger(
        name=name,
        when=pgtrigger.Before,
        operation=operation or (pgtrigger.Update | pgtrigger.Delete),
        condition=condition,
        func=_raise(code, message),
    )


def shift_must_be_open(name: str = "shift_must_be_open", column: str = "shift_id") -> Any:
    """Refuse rows that reference a shift that is not open (invariant 3).

    Applies on INSERT and on UPDATE that changes the shift. Later effects of a closed shift
    are posted to the acting user's current open shift instead (ARCHITECTURE 4.6).

    The shift row is read ``FOR SHARE``: a writer racing ``close_shift`` (which holds the
    shift row ``FOR UPDATE``) waits for the close to commit and then sees the shift closed,
    so nothing is ever booked into a shift after it closed.
    """
    return pgtrigger.Trigger(
        name=name,
        when=pgtrigger.Before,
        operation=pgtrigger.Insert | pgtrigger.Update,
        # Trigger DDL built at import time from code constants, never from user input.
        func=f"""
            IF NEW.{column} IS NOT NULL
               AND (TG_OP = 'INSERT' OR NEW.{column} IS DISTINCT FROM OLD.{column}) THEN
                PERFORM 1 FROM payments_shift s
                 WHERE s.id = NEW.{column} AND s.status = 'open' FOR SHARE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'SHIFT_NOT_OPEN: shift % is not open (table %)',
                        NEW.{column}, TG_TABLE_NAME;
                END IF;
            END IF;
            RETURN NEW;
        """,
    )


def truncate_guard(name: str = "truncate_guard") -> pgtrigger.Trigger:
    """Refuse ``TRUNCATE`` of a protected table unless the session role owns the table.

    Row triggers never see a TRUNCATE, so without this an append-only or frozen table could
    be wiped in one statement. The table owner (migrations, the test database flush) keeps
    the right; an application role with only DML grants (the production set-up recorded in
    ADR 0006) is refused even if it was granted TRUNCATE.
    """
    return pgtrigger.Trigger(
        name=name,
        level=pgtrigger.Statement,
        when=pgtrigger.Before,
        operation=pgtrigger.Truncate,
        func="""
            IF NOT pg_has_role(
                session_user,
                (SELECT c.relowner FROM pg_class c WHERE c.oid = TG_RELID),
                'MEMBER'
            ) THEN
                RAISE EXCEPTION 'APPEND_ONLY: % cannot be truncated', TG_TABLE_NAME;
            END IF;
            RETURN NULL;
        """,
    )


#: ``pgtrigger`` wraps every trigger body in ``_pgtrigger_should_ignore(TG_NAME)``, which
#: reads the session setting ``pgtrigger.ignore``: any connection could switch the guards off
#: with ``SET LOCAL pgtrigger.ignore = '{...}'``. Every trigger install re-creates that
#: function, so ``apps.core.signals`` replaces it after each ``migrate`` with this body,
#: which never ignores a trigger. The application never uses ``pgtrigger.ignore``.
LOCK_IGNORE_SQL = """
    CREATE OR REPLACE FUNCTION "public"._pgtrigger_should_ignore(trigger_name NAME)
    RETURNS BOOLEAN AS $$
    BEGIN
        RETURN FALSE;
    END;
    $$ LANGUAGE plpgsql;
"""


def lock_trigger_ignore(using: str = "default") -> None:
    """Install :data:`LOCK_IGNORE_SQL` (idempotent)."""
    from django.db import connections

    with connections[using].cursor() as cursor:
        cursor.execute(LOCK_IGNORE_SQL)


def parent_must_be_editable(
    name: str,
    *,
    code: str,
    parent_table: str,
    fk_column: str,
    editable_condition: str,
    operation: pgtrigger.Operation | None = None,
) -> pgtrigger.Trigger:
    """Refuse INSERT/UPDATE/DELETE (or ``operation``) of child rows whose parent is locked.

    ``editable_condition`` is SQL over alias ``p`` (the parent row), e.g. ``p.status = 'draft'``.
    A row whose parent no longer exists (deleted earlier in a cascade) is not checked.
    """
    return pgtrigger.Trigger(
        name=name,
        when=pgtrigger.Before,
        operation=operation or (pgtrigger.Insert | pgtrigger.Update | pgtrigger.Delete),
        # Trigger DDL built at import time from code constants, never from user input.
        func=f"""
            IF TG_OP IN ('UPDATE', 'DELETE') AND NOT EXISTS (
                SELECT 1 FROM {parent_table} p WHERE p.id = OLD.{fk_column} AND {editable_condition}
            ) AND EXISTS (SELECT 1 FROM {parent_table} p WHERE p.id = OLD.{fk_column}) THEN
                RAISE EXCEPTION '{code}: parent % of % row is locked', OLD.{fk_column},
                    TG_TABLE_NAME;
            END IF;
            IF TG_OP IN ('INSERT', 'UPDATE') AND NOT EXISTS (
                SELECT 1 FROM {parent_table} p WHERE p.id = NEW.{fk_column} AND {editable_condition}
            ) THEN
                RAISE EXCEPTION '{code}: parent % of % row is locked', NEW.{fk_column},
                    TG_TABLE_NAME;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        """,  # noqa: S608
    )
