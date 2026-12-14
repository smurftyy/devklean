from __future__ import annotations

from typing import Sequence

from devklean.deletion.history import HistoryItem, HistoryOperation, extract_command
from devklean.formatting import format_size

# 1.1: each operation gains `compressed_count` and an `items` list whose
# entries carry the archive details recorded by `clean --compress`.
HISTORY_OUTPUT_VERSION = "1.1"


def build_history_payload(operations: Sequence[HistoryOperation]) -> dict:
    """Build the canonical history result structure for renderers and tooling."""
    total_reclaimed_size = sum(op.reclaimed_size for op in operations)

    return {
        "version": HISTORY_OUTPUT_VERSION,
        "operations": [serialize_history_operation(op) for op in operations],
        "summary": {
            "count": len(operations),
            "total_reclaimed_size": total_reclaimed_size,
            "formatted_total_reclaimed_size": format_size(total_reclaimed_size),
        },
    }


def serialize_history_operation(operation: HistoryOperation) -> dict:
    return {
        "run_id": operation.run_id,
        "timestamp": operation.timestamp,
        "strategy": operation.strategy,
        "item_count": operation.item_count,
        "reclaimed_size": operation.reclaimed_size,
        "formatted_reclaimed_size": format_size(operation.reclaimed_size),
        "compressed_count": operation.compressed_count,
        "items": [serialize_history_item(item) for item in operation.items],
    }


def serialize_history_item(item: HistoryItem) -> dict:
    archive: dict | None = None
    if item.archive is not None and item.archive_name is not None:
        archive = {
            "name": item.archive_name,
            "path": item.archive.path,
            "format": item.archive.format,
            "compressed": item.archive.compressed,
            "original_size": item.archive.original_size,
            "compressed_size": item.archive.compressed_size,
            "extract_command": extract_command(item.archive.format, item.archive_name),
        }
    return {
        "original_path": item.original_path,
        "display_name": item.display_name,
        "size": item.size,
        "status": item.status,
        "compressed": item.compressed,
        "archive": archive,
    }
