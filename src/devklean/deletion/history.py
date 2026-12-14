from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import PurePath
from typing import Sequence

from devklean.deletion.compression import GZIP_FORMAT, ZSTD_FORMAT
from devklean.deletion.metadata import (
    STATUS_DELETED,
    DeletionArchive,
    StoredDeletionMetadata,
)


@dataclass(frozen=True)
class HistoryItem:
    """A single trashed item within a cleanup operation."""

    original_path: str
    display_name: str
    size: int
    status: str = STATUS_DELETED
    archive: DeletionArchive | None = None

    @property
    def compressed(self) -> bool:
        """True when what sits in the trash is an archive, not the directory."""
        return self.archive is not None and self.archive.compressed

    @property
    def archive_name(self) -> str | None:
        """File name of the archive as it appears in the OS trash."""
        if self.archive is None:
            return None
        return PurePath(self.archive.path).name


@dataclass(frozen=True)
class HistoryOperation:
    """A single cleanup operation aggregated from per-item metadata records."""

    run_id: str | None
    timestamp: str
    strategy: str
    item_count: int
    reclaimed_size: int
    items: tuple[HistoryItem, ...] = ()

    @property
    def compressed_count(self) -> int:
        return sum(1 for item in self.items if item.compressed)


def extract_command(archive_format: str, archive_name: str) -> str:
    """Return the shell command that extracts a devklean archive.

    ``tar -xzf`` handles gzip on GNU tar and bsdtar (macOS, Windows 10+);
    zstd needs the explicit ``--zstd`` filter flag.

    The archive name is quoted for POSIX shells (and PowerShell, for names
    without a single quote) because it inherits the target directory's name,
    which may contain spaces or shell metacharacters.
    """
    name = shlex.quote(archive_name)
    if archive_format == ZSTD_FORMAT:
        return f"tar --zstd -xf {name}"
    if archive_format == GZIP_FORMAT:
        return f"tar -xzf {name}"
    return f"tar -xf {name}"


def _history_item(stored: StoredDeletionMetadata) -> HistoryItem:
    record = stored.record
    return HistoryItem(
        original_path=record.item.original_path,
        display_name=record.item.display_name,
        size=record.item.size,
        status=record.status,
        archive=record.archive,
    )


def build_history(
    records: Sequence[StoredDeletionMetadata],
) -> tuple[HistoryOperation, ...]:
    """Aggregate per-item deletion records into cleanup operations.

    Records sharing a ``run_id`` are grouped into one operation. Legacy
    records without a ``run_id`` each become their own single-item operation.
    Operations are returned newest-first by timestamp.
    """
    grouped: dict[str, list[StoredDeletionMetadata]] = {}
    ungrouped: list[StoredDeletionMetadata] = []

    for stored in records:
        run_id = stored.record.run_id
        if run_id is None:
            ungrouped.append(stored)
        else:
            grouped.setdefault(run_id, []).append(stored)

    operations: list[HistoryOperation] = []

    for run_id, group in grouped.items():
        first = group[0].record
        operations.append(
            HistoryOperation(
                run_id=run_id,
                timestamp=first.timestamp,
                strategy=first.strategy,
                item_count=len(group),
                reclaimed_size=sum(entry.record.item.size for entry in group),
                items=tuple(_history_item(entry) for entry in group),
            )
        )

    for stored in ungrouped:
        record = stored.record
        operations.append(
            HistoryOperation(
                run_id=None,
                timestamp=record.timestamp,
                strategy=record.strategy,
                item_count=1,
                reclaimed_size=record.item.size,
                items=(_history_item(stored),),
            )
        )

    operations.sort(key=lambda op: op.timestamp, reverse=True)
    return tuple(operations)


def compressed_items(
    operations: Sequence[HistoryOperation],
) -> tuple[tuple[HistoryOperation, HistoryItem], ...]:
    """Return every compressed item, newest operation first."""
    return tuple((op, item) for op in operations for item in op.items if item.compressed)
