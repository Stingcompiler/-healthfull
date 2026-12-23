"""Moving a test database to other migrations and back, for tests of data migrations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor


class _Executor(MigrationExecutor):
    """Undoes migrations without rendering every model again for the unrelated ones.

    Django renders the models at the first undone migration of its full plan, then once more
    for each operation after it, whatever app that belongs to: about a minute per test. Here
    the undone migrations come last. The order stays valid: whatever depends on an undone
    migration is undone with it.
    """

    def _migrate_all_backwards(self, plan: Any, full_plan: Any, fake: bool) -> Any:
        undone = {migration for migration, _ in plan}
        kept_first = sorted(full_plan, key=lambda step: step[0] in undone)
        backwards: Any = super()._migrate_all_backwards  # type: ignore[misc]  # not in stubs
        return backwards(plan, kept_first, fake)


def latest() -> list[tuple[str, str]]:
    """The last migration of every app. Not of one app only: undoing a migration also undoes
    those of other apps that depend on it."""
    return list(MigrationExecutor(connection).loader.graph.leaf_nodes())


def migrate(targets: Sequence[tuple[str, str]]) -> None:
    _Executor(connection).migrate(list(targets))
