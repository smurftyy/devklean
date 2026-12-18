from __future__ import annotations

from datetime import datetime
from typing import Protocol, Sequence

from devklean.deletion.history import HistoryOperation
from devklean.deletion.stats import CleanupStats
from devklean.docker_usage import DockerReport
from devklean.models import CleanableItem, DeleteResult


class Renderer(Protocol):
    """Output abstraction for presenting devklean results to the user."""

    def scan_start(self, root: str) -> None: ...

    def scan_summary(
        self, items: list[CleanableItem], docker: DockerReport | None = None
    ) -> int: ...

    def nothing_to_clean(self, docker: DockerReport | None = None) -> None: ...

    def dry_run_nothing_deleted(self) -> None: ...

    def dry_run_selected(self, count: int) -> None: ...

    def aborted(self) -> None: ...

    def no_items_selected(self) -> None: ...

    def invalid_directory(self, path: str) -> None: ...

    def confirm_prompt(self, count: int, total_size: int = 0) -> str: ...

    def deletion_result(self, result: DeleteResult) -> None: ...

    def permission_warnings(self, paths: Sequence[str]) -> None: ...

    def history(
        self,
        operations: Sequence[HistoryOperation],
        invalid_count: int,
        verbose: bool = False,
    ) -> None: ...

    def stats(
        self,
        all_time: CleanupStats,
        window: CleanupStats | None,
        since: datetime | None,
        invalid_count: int,
    ) -> None: ...
