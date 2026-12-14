"""A thin adapter from MCP tool calls to devklean's existing internals.

Nothing here reimplements scanning, signature matching, safety checks or
deletion. Each method calls the same functions the CLI commands call and turns
the result into a JSON-serializable dict. The module does not import the MCP
SDK, so it is usable and testable on every Python version devklean supports.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from devklean.config import ConfigManager
from devklean.config.models import DEFAULT_COMPRESS_FORMAT, DEFAULT_COMPRESS_MIN_SIZE, AppConfig
from devklean.deletion.history import build_history
from devklean.deletion.integrity import check_integrity
from devklean.deletion.metadata import MetadataManager
from devklean.deletion.safety import SafetyValidator
from devklean.formatting import format_size
from devklean.mcp.registry import ScanRegistry
from devklean.mcp.roots import AllowedRoots
from devklean.models import CleanableItem, DeleteResult
from devklean.output.history_payload import build_history_payload
from devklean.output.scan_payload import build_scan_payload, serialize_cleanable_item
from devklean.scanner.scanner import get_dir_size, scan_tree
from devklean.signatures import match_signature
from devklean.signatures.analysis import analyze_candidates
from devklean.signatures.registry import ArtifactSignature, lookup
from devklean.signatures.staleness import StalenessResult

DEFAULT_MAX_ITEMS = 50
DEFAULT_MAX_BYTES = 10 * 1024**3  # 10 GiB per clean call
DEFAULT_HISTORY_LIMIT = 20
MAX_HISTORY_LIMIT = 500

# An item may grow a little between scan and clean (a running install, a
# cache write) without the clean being refused; growth beyond this suggests the
# directory is in active use and the agent should scan again.
SIZE_DRIFT_RATIO = 0.10
SIZE_DRIFT_MIN_BYTES = 100 * 1024 * 1024


class CleanRefusedError(ValueError):
    """A clean request was refused; nothing was moved."""


@dataclass(frozen=True)
class CleanLimits:
    max_items: int = DEFAULT_MAX_ITEMS
    max_bytes: int = DEFAULT_MAX_BYTES


def _load_config(root: str) -> AppConfig:
    """Load config the way the CLI would when run from ``root``."""
    return ConfigManager(project_dir=Path(root)).load()


def _delete_items(*args: Any, **kwargs: Any) -> DeleteResult:
    # Imported lazily, like the CLI's clean command, so read-only tools never
    # import send2trash.
    from devklean.deletion.trash import delete_items

    return delete_items(*args, **kwargs)


class DevkleanAdapter:
    """Implements each MCP tool on top of devklean's internals."""

    def __init__(
        self,
        roots: AllowedRoots,
        *,
        registry: ScanRegistry | None = None,
        validator: SafetyValidator | None = None,
        limits: CleanLimits | None = None,
        metadata_manager_factory: Callable[[], MetadataManager] = MetadataManager,
        config_loader: Callable[[str], AppConfig] = _load_config,
    ) -> None:
        self.roots = roots
        self.registry = registry or ScanRegistry()
        self.validator = validator or SafetyValidator()
        self.limits = limits or CleanLimits()
        self._metadata = metadata_manager_factory
        self._load_config = config_loader

    # ------------------------------------------------------------------ read

    def scan(self, path: str) -> dict[str, Any]:
        root = self.roots.resolve_dir(path)
        config = self._load_config(root)
        report = scan_tree(root, settings=config.scan_settings)
        items = self._in_scope(report.items)
        record = self.registry.add(root, items)
        ids_by_path = {item.path: item_id for item_id, item in record.items.items()}

        payload = build_scan_payload(root, items, report.permission_errors)
        for entry in payload["items"]:
            entry["item_id"] = ids_by_path[entry["path"]]
            signature = lookup(entry["type"])
            entry["regenerate_command"] = signature.regenerate_command if signature else None
        payload["scan_id"] = record.scan_id
        payload["expires_at"] = _iso(record.expires_at)
        return payload

    def _in_scope(self, items: Sequence[CleanableItem]) -> list[CleanableItem]:
        """Drop matches that are symbolic links or resolve outside the roots.

        ``scan_tree`` lists a directory entry by name, so a symlink named like a
        target (for example ``node_modules -> /elsewhere``) would otherwise be
        reported with details of a tree outside the allowed roots. ``clean``
        already refuses such items; this keeps them out of read results too.
        """
        kept: list[CleanableItem] = []
        for item in items:
            if os.path.islink(item.path):
                continue
            if not self.roots.contains(os.path.realpath(item.path)):
                continue
            kept.append(item)
        return kept

    def explain(self, path: str) -> dict[str, Any]:
        real = self.roots.resolve_dir(path)
        signature = match_signature(real)
        if signature is None:
            return {
                "path": real,
                "matched": False,
                "message": (
                    "No artifact signature matches this directory name. devklean gives "
                    "no risk or confidence verdict for unrecognized directories."
                ),
            }
        result: dict[str, Any] = {"path": real, "matched": True}
        result.update(_serialize_signature(signature))
        return result

    def analyze(self, path: str) -> dict[str, Any]:
        root = self.roots.resolve_dir(path)
        config = self._load_config(root)
        report = scan_tree(root, settings=config.scan_settings)
        analysis = analyze_candidates(root, self._in_scope(report.items))
        health = analysis.health
        return {
            "root": analysis.root,
            "health": {
                "score": health.score,
                "formula": health.formula,
                "inputs": {
                    "recognized_weighted_size": health.inputs.recognized_weighted_size,
                    "recognized_total_size": health.inputs.recognized_total_size,
                    "unrecognized_total_size": health.inputs.unrecognized_total_size,
                    "lockfile_conflicts": health.inputs.lockfile_conflicts,
                },
            },
            "recognized": [
                dict(
                    serialize_cleanable_item(candidate.item),
                    **_serialize_signature(candidate.signature),
                    staleness=_serialize_staleness(candidate.staleness),
                )
                for candidate in analysis.recognized
            ],
            "unrecognized": [serialize_cleanable_item(item) for item in analysis.unrecognized],
            "lockfile_conflicts": [
                {"project_root": c.project_root, "lockfiles": list(c.lockfiles)}
                for c in analysis.lockfile_conflicts
            ],
            "permission_errors": list(report.permission_errors),
        }

    def doctor(self) -> dict[str, Any]:
        """Report metadata-store health. Never removes anything."""
        manager = self._metadata()
        report = check_integrity(manager)
        return {
            "healthy": report.healthy,
            "metadata_dir": str(manager.storage_dir),
            "valid_records": len(report.valid),
            "corrupt_records": [
                {"file": entry.path.name, "reason": entry.reason} for entry in report.corrupt
            ],
            "note": (
                None
                if report.healthy
                else "Run `devklean doctor` in a terminal to review and remove corrupt records."
            ),
        }

    def history(self, limit: int = DEFAULT_HISTORY_LIMIT) -> dict[str, Any]:
        if limit < 1 or limit > MAX_HISTORY_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_HISTORY_LIMIT}.")
        snapshot = self._metadata().load_records()
        operations = build_history(snapshot.records)
        payload = build_history_payload(operations[:limit])
        payload["total_operations"] = len(operations)
        payload["invalid_records"] = snapshot.invalid_count
        return payload

    # ----------------------------------------------------------------- clean

    def clean(
        self,
        scan_id: str,
        item_ids: Sequence[str],
        *,
        dry_run: bool = True,
        compress: bool = False,
    ) -> dict[str, Any]:
        """Move items from a recent scan to the trash, or plan doing so.

        Every item is re-validated at call time. If any item fails a check the
        whole request is refused and nothing is moved, so the set that runs is
        always exactly the set that was asked for.
        """
        record = self.registry.get(scan_id)
        requested = list(dict.fromkeys(item_ids))
        if not requested:
            raise CleanRefusedError("item_ids is empty; pass ids from a scan result.")
        unknown = [item_id for item_id in requested if item_id not in record.items]
        if unknown:
            raise CleanRefusedError(f"Unknown item_ids for scan '{scan_id}': {', '.join(unknown)}.")
        if len(requested) > self.limits.max_items:
            raise CleanRefusedError(
                f"{len(requested)} items requested; the limit per call is "
                f"{self.limits.max_items}. Split the request."
            )

        items = [record.items[item_id] for item_id in requested]
        current_sizes: dict[str, int] = {}
        refusals: list[dict[str, str]] = []
        for item_id, item in zip(requested, items):
            reason, size = self._revalidate(item)
            if reason is not None:
                refusals.append({"item_id": item_id, "path": item.path, "reason": reason})
            else:
                current_sizes[item.path] = size
        if refusals:
            details = "; ".join(f"{r['path']}: {r['reason']}" for r in refusals)
            raise CleanRefusedError(f"Nothing was moved. Refused items: {details}")

        total = sum(current_sizes.values())
        if total > self.limits.max_bytes:
            raise CleanRefusedError(
                f"Requested items total {format_size(total)}; the limit per call is "
                f"{format_size(self.limits.max_bytes)}. Split the request."
            )

        planned = [
            {
                "item_id": item_id,
                "path": item.path,
                "type": item.name,
                "size": current_sizes[item.path],
                "formatted_size": format_size(current_sizes[item.path]),
            }
            for item_id, item in zip(requested, items)
        ]
        base: dict[str, Any] = {
            "scan_id": scan_id,
            "dry_run": dry_run,
            "destination": "trash",
            "items": planned,
            "summary": {
                "count": len(planned),
                "total_size": total,
                "formatted_total_size": format_size(total),
            },
        }
        if dry_run:
            base["message"] = (
                f"Dry run: {len(planned)} item(s), {format_size(total)}, would be moved to "
                "the trash. Nothing was changed."
            )
            return base

        config = self._load_config(record.root)
        defaults = config.defaults
        sized_items = [
            CleanableItem(
                path=item.path,
                name=item.name,
                size=current_sizes[item.path],
                display_label=item.display_label,
            )
            for item in items
        ]
        result = _delete_items(
            sized_items,
            total,
            validator=self.validator,
            metadata_manager=self._metadata(),
            compress=compress,
            compress_min_size=getattr(defaults, "compress_min_size", DEFAULT_COMPRESS_MIN_SIZE),
            compress_format=getattr(defaults, "compress_format", DEFAULT_COMPRESS_FORMAT),
        )
        moved_size = sum(current_sizes[path] for path in result.deleted)
        base.update(
            {
                "moved": list(result.deleted),
                "failed": [{"path": f.path, "error": f.error} for f in result.failed],
                "partial": [
                    {
                        "path": p.path,
                        "error": p.error,
                        "archive_path": p.archive_path,
                        "archive_format": p.archive_format,
                    }
                    for p in result.partial
                ],
                "moved_size": moved_size,
                "formatted_moved_size": format_size(moved_size),
                "message": (
                    f"Moved {result.deleted_count} item(s) (~{format_size(moved_size)}) to the "
                    "trash. Space is freed when the trash is emptied, and items can be "
                    "restored from the trash until then."
                ),
            }
        )
        return base

    def describe(self, scan_id: str, item_ids: Sequence[str]) -> list[dict[str, Any]]:
        """Paths and scan-time sizes for ``item_ids``, without touching disk."""
        record = self.registry.get(scan_id)
        described = []
        for item_id in dict.fromkeys(item_ids):
            item = record.items.get(item_id)
            if item is None:
                raise CleanRefusedError(f"Unknown item_id '{item_id}' for scan '{scan_id}'.")
            described.append(
                {
                    "item_id": item_id,
                    "path": item.path,
                    "size": item.size,
                    "formatted_size": format_size(item.size),
                }
            )
        return described

    def _revalidate(self, item: CleanableItem) -> tuple[str | None, int]:
        path = item.path
        if os.path.islink(path):
            return "it is now a symbolic link", 0
        if not os.path.isdir(path):
            return "it no longer exists or is not a directory", 0
        real = os.path.realpath(path)
        if os.path.normcase(real) != os.path.normcase(os.path.abspath(path)):
            return "its location resolves through a symbolic link changed since the scan", 0
        if not self.roots.contains(real):
            return "it is outside the allowed roots", 0
        violation = self.validator.validate(path)
        if violation is not None:
            return violation.message, 0
        if os.path.basename(real) != item.name:
            return "its directory name no longer matches the scanned artifact type", 0
        size = get_dir_size(path)
        allowed = item.size + max(int(item.size * SIZE_DRIFT_RATIO), SIZE_DRIFT_MIN_BYTES)
        if size > allowed:
            return (
                f"it grew from {format_size(item.size)} to {format_size(size)} since the "
                "scan; scan again before cleaning",
                size,
            )
        return None, size


def _serialize_signature(signature: ArtifactSignature) -> dict[str, Any]:
    return {
        "dir_name": signature.dir_name,
        "ecosystem": signature.ecosystem,
        "generated_by": signature.generated_by,
        "regenerate_command": signature.regenerate_command,
        "risk": signature.risk.value,
        "confidence": signature.confidence,
        "rationale": signature.rationale,
    }


def _serialize_staleness(staleness: StalenessResult) -> dict[str, Any]:
    return {
        "known": staleness.known,
        "source": staleness.source,
        "last_activity": (
            staleness.last_activity.isoformat() if staleness.last_activity is not None else None
        ),
        "days_since": staleness.days_since,
        "detail": staleness.detail,
    }


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
