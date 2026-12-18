"""Root scoping and scan registry for the MCP server (no MCP SDK needed)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from devklean.mcp.registry import ScanNotFoundError, ScanRegistry
from devklean.mcp.roots import AllowedRoots, ScopeError
from devklean.models import CleanableItem
from mcp_helpers import symlink_or_skip


def test_resolves_relative_path_against_first_root(tmp_path: Path) -> None:
    (tmp_path / "a" / "proj").mkdir(parents=True)
    roots = AllowedRoots([str(tmp_path / "a")])

    assert roots.resolve_dir("proj") == os.path.realpath(str(tmp_path / "a" / "proj"))


def test_rejects_path_outside_roots(tmp_path: Path) -> None:
    (tmp_path / "inside").mkdir()
    (tmp_path / "outside").mkdir()
    roots = AllowedRoots([str(tmp_path / "inside")])

    with pytest.raises(ScopeError, match="outside the allowed roots"):
        roots.resolve_dir(str(tmp_path / "outside"))


def test_rejects_parent_traversal(tmp_path: Path) -> None:
    (tmp_path / "inside").mkdir()
    roots = AllowedRoots([str(tmp_path / "inside")])

    with pytest.raises(ScopeError, match="outside the allowed roots"):
        roots.resolve_dir("../")


def test_rejects_sibling_with_shared_prefix(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work-other").mkdir()
    roots = AllowedRoots([str(tmp_path / "work")])

    with pytest.raises(ScopeError):
        roots.resolve_dir(str(tmp_path / "work-other"))


def test_rejects_symlink_escaping_root(tmp_path: Path) -> None:
    inside = tmp_path / "inside"
    outside = tmp_path / "outside"
    inside.mkdir()
    outside.mkdir()
    symlink_or_skip(inside / "escape", outside)
    roots = AllowedRoots([str(inside)])

    with pytest.raises(ScopeError, match="outside the allowed roots"):
        roots.resolve_dir(str(inside / "escape"))


def test_rejects_non_directory_and_empty_and_null(tmp_path: Path) -> None:
    (tmp_path / "file.txt").write_text("x")
    roots = AllowedRoots([str(tmp_path)])

    with pytest.raises(ScopeError, match="not a directory"):
        roots.resolve_dir("file.txt")
    with pytest.raises(ScopeError):
        roots.resolve_dir("  ")
    with pytest.raises(ScopeError, match="null byte"):
        roots.resolve_dir("a\x00b")


def test_root_cannot_be_filesystem_root() -> None:
    with pytest.raises(ScopeError, match="filesystem root"):
        AllowedRoots([os.path.abspath(os.sep)])


def test_root_cannot_be_protected_directory(tmp_path: Path) -> None:
    from devklean.deletion.safety import SafetyValidator

    validator = SafetyValidator(protected_paths=frozenset({os.path.realpath(str(tmp_path))}))
    with pytest.raises(ScopeError, match="protected"):
        AllowedRoots([str(tmp_path)], validator=validator)


def test_root_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ScopeError, match="not a directory"):
        AllowedRoots([str(tmp_path / "missing")])


def _item(path: str) -> CleanableItem:
    return CleanableItem(path=path, name="node_modules", size=1, display_label="Node.js")


def test_registry_issues_opaque_unique_ids() -> None:
    registry = ScanRegistry()
    record = registry.add("/r", [_item("/r/a/node_modules"), _item("/r/b/node_modules")])

    assert record.scan_id.startswith("scan_")
    assert len(record.items) == 2
    assert all(item_id.startswith("item_") for item_id in record.items)
    assert registry.get(record.scan_id) is record


def test_registry_expires_scans() -> None:
    now = [1000.0]
    registry = ScanRegistry(ttl_seconds=60, clock=lambda: now[0])
    record = registry.add("/r", [_item("/r/node_modules")])

    now[0] += 61
    with pytest.raises(ScanNotFoundError, match="expired"):
        registry.get(record.scan_id)


def test_registry_unknown_id() -> None:
    with pytest.raises(ScanNotFoundError):
        ScanRegistry().get("scan_nope")


def test_registry_evicts_oldest_beyond_capacity() -> None:
    registry = ScanRegistry(max_scans=2)
    first = registry.add("/r", [])
    registry.add("/r", [])
    registry.add("/r", [])

    with pytest.raises(ScanNotFoundError):
        registry.get(first.scan_id)
