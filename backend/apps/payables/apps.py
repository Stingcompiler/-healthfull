from __future__ import annotations

from django.apps import AppConfig


class PayablesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.payables"
    label = "payables"
    verbose_name = "Supplier debts and expenses"

    def ready(self) -> None:
        # Register this app's permission codes (ARCHITECTURE 4.10).
        from apps.payables import permissions  # noqa: F401
