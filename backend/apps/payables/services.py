"""Write paths of the ``payables`` app (ADR 0036): supplier accounts (``accounts``), payment
vouchers (``vouchers``) and the expense categories."""

from __future__ import annotations

import re

import pghistory
from django.db import transaction

from apps.core.models import User
from apps.core.services import require_permission
from apps.payables.models import ExpenseCategory
from domain.errors import DomainError

__all__ = ["create_category", "update_category"]


def _names(name_ar: str, name_en: str) -> tuple[str, str]:
    ar, en = name_ar.strip()[:120], name_en.strip()[:120]
    if not ar and not en:
        raise DomainError("CATEGORY_NAME_REQUIRED", "Give the category a name")
    return ar or en, en or ar


def create_category(*, name_ar: str, name_en: str, actor: User) -> ExpenseCategory:
    """Raises:
    PermissionRequired: without ``payables.manage``.
    DomainError: ``CATEGORY_NAME_REQUIRED``, ``CATEGORY_DUPLICATE``.
    """
    require_permission(actor, "payables.manage")
    ar, en = _names(name_ar, name_en)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="expense category"):
        _refuse_duplicate(ar, en)
        code = _free_code(en)
        return ExpenseCategory.objects.create(code=code, name_ar=ar, name_en=en)


def _refuse_duplicate(ar: str, en: str, own_id: int = 0) -> None:
    others = ExpenseCategory.objects.exclude(pk=own_id)
    if others.filter(name_ar=ar).exists() or others.filter(name_en__iexact=en).exists():
        raise DomainError("CATEGORY_DUPLICATE", "A category has this name already")


def _free_code(name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:24] or "CATEGORY"
    code, n = base, 1
    while ExpenseCategory.objects.filter(code=code).exists():
        n += 1
        code = f"{base}_{n}"
    return code


def update_category(
    category_id: int, *, name_ar: str, name_en: str, active: bool, actor: User
) -> ExpenseCategory:
    """Rename a category or stop using it. Past expenses keep it.

    Raises:
        PermissionRequired: without ``payables.manage``.
        DomainError: ``CATEGORY_NAME_REQUIRED``, ``CATEGORY_DUPLICATE``.
    """
    require_permission(actor, "payables.manage")
    ar, en = _names(name_ar, name_en)
    with transaction.atomic(), pghistory.context(user=actor.pk, reason="expense category"):
        category = ExpenseCategory.objects.select_for_update().get(pk=category_id)
        _refuse_duplicate(ar, en, category.pk)
        category.name_ar, category.name_en, category.active = ar, en, active
        category.save(update_fields=["name_ar", "name_en", "active"])
    return category
