"""Shared builders for the MCP server tests (no MCP SDK imports)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from devklean.config import ConfigManager
from devklean.deletion.metadata import MetadataManager
from devklean.mcp.adapter import CleanLimits, DevkleanAdapter
from devklean.mcp.registry import ScanRegistry
from devklean.mcp.roots import AllowedRoots


def make_adapter(
    workspace: Path,
    *,
    limits: CleanLimits | None = None,
    registry: ScanRegistry | None = None,
) -> DevkleanAdapter:
    """An adapter scoped to ``workspace`` that never reads the user's own
    config file or metadata store."""
    config_path = workspace.parent / "no-config.toml"
    metadata_dir = workspace.parent / "metadata"
    return DevkleanAdapter(
        AllowedRoots([str(workspace)]),
        registry=registry,
        limits=limits,
        metadata_manager_factory=lambda: MetadataManager(storage_dir=metadata_dir),
        config_loader=lambda root: ConfigManager(
            config_path=config_path, project_dir=Path(root)
        ).load(),
    )


def make_workspace(tmp_path: Path) -> Path:
    """A workspace with one project holding node_modules and .venv."""
    workspace = tmp_path / "workspace"
    project = workspace / "app"
    (project / "node_modules" / "left-pad").mkdir(parents=True)
    (project / "node_modules" / "left-pad" / "index.js").write_text("module.exports = 1;\n")
    (project / ".venv").mkdir()
    (project / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (project / "package.json").write_text("{}\n")
    return workspace


def symlink_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - Windows without privilege
        pytest.skip(f"symlinks unavailable: {exc}")


def ids_by_type(scan_payload: dict) -> dict[str, str]:
    return {item["type"]: item["item_id"] for item in scan_payload["items"]}
