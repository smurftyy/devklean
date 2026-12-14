from __future__ import annotations

import json
import sys
from datetime import datetime
from typing import Sequence

from devklean.deletion.history import HistoryOperation
from devklean.deletion.stats import CleanupStats
from devklean.docker_usage import DockerReport
from devklean.models import CleanableItem, DeleteResult
from devklean.output.history_payload import build_history_payload
from devklean.output.scan_payload import (
    build_error_payload,
    build_scan_payload,
)
from devklean.output.stats_payload import build_stats_payload


class JsonRenderer:
    """Machine-readable JSON output for tooling and automation."""

    def __init__(self, *, stream=None) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._root = ""
        self._permission_errors: list[str] = []

    def scan_start(self, root: str) -> None:
        self._root = root

    def scan_summary(self, items: list[CleanableItem], docker: DockerReport | None = None) -> int:
        payload = build_scan_payload(self._root, items, self._permission_errors, docker)
        self._emit(payload)
        return payload["summary"]["total_size"]

    def nothing_to_clean(self, docker: DockerReport | None = None) -> None:
        self._emit(build_scan_payload(self._root, [], self._permission_errors, docker))

    def dry_run_nothing_deleted(self) -> None:
        pass

    def dry_run_selected(self, count: int) -> None:
        pass

    def aborted(self) -> None:
        pass

    def no_items_selected(self) -> None:
        pass

    def invalid_directory(self, path: str) -> None:
        self._emit(
            build_error_payload(
                "invalid_directory",
                f"'{path}' is not a directory.",
            )
        )

    def confirm_prompt(self, count: int, total_size: int = 0) -> str:
        raise NotImplementedError("confirm_prompt is not supported in JSON mode")

    def deletion_result(self, result: DeleteResult) -> None:
        pass

    def permission_warnings(self, paths) -> None:
        # Captured here and emitted in the scan payload so JSON consumers see
        # the same skipped-path information the text renderer prints.
        self._permission_errors = list(paths)

    def history(
        self,
        operations: Sequence[HistoryOperation],
        invalid_count: int,
        verbose: bool = False,
    ) -> None:
        # JSON always carries per-item detail; `verbose` only affects text.
        self._emit(build_history_payload(operations))

    def stats(
        self,
        all_time: CleanupStats,
        window: CleanupStats | None,
        since: datetime | None,
        invalid_count: int,
    ) -> None:
        self._emit(build_stats_payload(all_time, window, since, invalid_count))

    def _emit(self, payload: dict) -> None:
        json.dump(payload, self._stream, indent=2)
        self._stream.write("\n")
