from __future__ import annotations

from django.apps import AppConfig


class DoctorSharesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.doctor_shares"
    label = "doctor_shares"
    verbose_name = "Doctor fee shares"

    def ready(self) -> None:
        # Register this app's permission codes (ARCHITECTURE 4.10).
        from apps.doctor_shares import permissions  # noqa: F401
