"""Aggregate cleanup statistics from the deletion metadata store."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

from devklean.deletion.metadata import STATUS_PARTIAL, StoredDeletionMetadata

_RELATIVE_SINCE = re.compile(r"^(\d+)([hdw])$")
_UNIT_TO_KWARG = {"h": "hours", "d": "days", "w": "weeks"}


@dataclass(frozen=True)
class TypeBreakdown:
    """Totals for one artifact type (keyed by the recorded display name)."""

    name: str
    item_count: int
    size: int


@dataclass(frozen=True)
class CleanupStats:
    operation_count: int
    item_count: int
    reclaimed_size: int
    compressed_count: int
    archive_size: int
    partial_count: int
    by_type: tuple[TypeBreakdown, ...]


def parse_since(value: str, *, now: datetime | None = None) -> datetime:
    """Parse a ``--since`` value into an aware UTC datetime.

    Accepts a relative window (``12h``, ``7d``, ``4w``) or an ISO 8601 date or
    datetime (``2026-11-01``, ``2026-11-01T09:30``). Naive values are read as
    local time. Raises ``ValueError`` for anything else.
    """
    text = value.strip()
    match = _RELATIVE_SINCE.match(text)
    if match:
        amount, unit = int(match.group(1)), match.group(2)
        current = now if now is not None else datetime.now(timezone.utc)
        return current - timedelta(**{_UNIT_TO_KWARG[unit]: amount})

    # datetime.fromisoformat() accepts a trailing "Z" only from Python 3.11.
    iso = text[:-1] + "+00:00" if text[-1:] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise ValueError(
            f"invalid --since value {value!r}: use a window like 7d, 4w or 12h, "
            "or a date like 2026-11-01"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(timezone.utc)


def _record_time(stored: StoredDeletionMetadata) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(stored.record.timestamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def filter_since(
    records: Sequence[StoredDeletionMetadata], since: datetime
) -> tuple[StoredDeletionMetadata, ...]:
    """Keep records at or after ``since``; unparseable timestamps are dropped."""
    kept: list[StoredDeletionMetadata] = []
    for stored in records:
        when = _record_time(stored)
        if when is not None and when >= since:
            kept.append(stored)
    return tuple(kept)


def compute_stats(records: Sequence[StoredDeletionMetadata]) -> CleanupStats:
    """Summarise records the same way ``history`` groups them.

    Records sharing a ``run_id`` are one operation; legacy records without a
    ``run_id`` each count as their own operation, matching ``build_history``.
    """
    run_ids: set[str] = set()
    legacy_operations = 0
    reclaimed = 0
    compressed = 0
    archive_size = 0
    partial = 0
    by_type: dict[str, list[int]] = {}

    for stored in records:
        record = stored.record
        if record.run_id is None:
            legacy_operations += 1
        else:
            run_ids.add(record.run_id)

        # A partial deletion left the original directory on disk (only its
        # archive reached the trash), so its size was not reclaimed.
        is_partial = record.status == STATUS_PARTIAL
        if is_partial:
            partial += 1
        else:
            reclaimed += record.item.size

        archive = record.archive
        if archive is not None and archive.compressed:
            compressed += 1
            if archive.compressed_size is not None:
                archive_size += archive.compressed_size

        totals = by_type.setdefault(record.item.display_name, [0, 0])
        totals[0] += 1
        if not is_partial:
            totals[1] += record.item.size

    breakdown = tuple(
        TypeBreakdown(name=name, item_count=count, size=size)
        for name, (count, size) in sorted(by_type.items(), key=lambda kv: (-kv[1][1], kv[0]))
    )

    return CleanupStats(
        operation_count=len(run_ids) + legacy_operations,
        item_count=len(records),
        reclaimed_size=reclaimed,
        compressed_count=compressed,
        archive_size=archive_size,
        partial_count=partial,
        by_type=breakdown,
    )
