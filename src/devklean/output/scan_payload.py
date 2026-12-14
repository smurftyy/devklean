from __future__ import annotations

from typing import Sequence

from devklean.docker_usage import DockerReport
from devklean.formatting import format_size
from devklean.models import CleanableItem
from devklean.output.sorting import items_by_size_desc

SCAN_OUTPUT_VERSION = "1.0"


def build_scan_payload(
    root: str,
    items: list[CleanableItem],
    permission_errors: Sequence[str] = (),
    docker: DockerReport | None = None,
) -> dict:
    """Build the canonical scan result structure for renderers and tooling.

    The ``docker`` key is present only when Docker reporting ran (it is
    omitted when disabled in config); its ``status`` says whether data is
    available. Docker usage is informational and never part of ``items`` or
    ``summary``.
    """
    sorted_items = items_by_size_desc(items)
    total_size = sum(item.size for item in items)

    payload = {
        "version": SCAN_OUTPUT_VERSION,
        "root": root,
        "items": [serialize_cleanable_item(item) for item in sorted_items],
        "permission_errors": list(permission_errors),
        "summary": {
            "count": len(sorted_items),
            "total_size": total_size,
            "formatted_total_size": format_size(total_size),
        },
    }
    if docker is not None and docker.status != "disabled":
        payload["docker"] = serialize_docker_report(docker)
    return payload


def serialize_docker_report(report: DockerReport) -> dict:
    return {
        "status": report.status,
        "message": report.message or None,
        "restorable": False,
        "rows": [
            {
                "type": row.type,
                "total_count": row.total_count,
                "active_count": row.active_count,
                "size": row.size,
                "formatted_size": format_size(row.size),
                "reclaimable": row.reclaimable,
                "formatted_reclaimable": format_size(row.reclaimable),
            }
            for row in report.rows
        ],
        "summary": {
            "total_size": report.total_size,
            "total_reclaimable": report.total_reclaimable,
            "formatted_total_reclaimable": format_size(report.total_reclaimable),
        },
    }


def serialize_cleanable_item(item: CleanableItem) -> dict:
    return {
        "path": item.path,
        "display_name": item.display_label,
        "size": item.size,
        "formatted_size": format_size(item.size),
        "type": item.name,
    }


def build_error_payload(code: str, message: str) -> dict:
    return {
        "version": SCAN_OUTPUT_VERSION,
        "error": {
            "code": code,
            "message": message,
        },
    }
