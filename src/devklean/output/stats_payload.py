from __future__ import annotations

from datetime import datetime

from devklean.deletion.stats import CleanupStats
from devklean.formatting import format_size

STATS_OUTPUT_VERSION = "1.0"


def build_stats_payload(
    all_time: CleanupStats,
    window: CleanupStats | None,
    since: datetime | None,
    invalid_count: int,
) -> dict:
    """Build the canonical ``stats`` result structure for renderers and tooling."""
    return {
        "version": STATS_OUTPUT_VERSION,
        "all_time": serialize_stats(all_time),
        "since": since.isoformat() if since is not None else None,
        "window": serialize_stats(window) if window is not None else None,
        "skipped_corrupt_records": invalid_count,
    }


def serialize_stats(stats: CleanupStats) -> dict:
    return {
        "operation_count": stats.operation_count,
        "item_count": stats.item_count,
        "reclaimed_size": stats.reclaimed_size,
        "formatted_reclaimed_size": format_size(stats.reclaimed_size),
        "compressed_count": stats.compressed_count,
        "archive_size": stats.archive_size,
        "partial_count": stats.partial_count,
        "by_type": [
            {
                "name": entry.name,
                "item_count": entry.item_count,
                "size": entry.size,
                "formatted_size": format_size(entry.size),
            }
            for entry in stats.by_type
        ],
    }
