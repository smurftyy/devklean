"""Shared pytest fixtures for devklean tests."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_real_docker(monkeypatch):
    """Keep in-process tests independent of whether Docker is installed.

    ``scan``/``analyze``/``doctor`` query the Docker CLI for a read-only usage
    report; tests that exercise that path inject their own fake runner.
    """
    monkeypatch.setattr("devklean.docker_usage._find_docker", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_localnet(monkeypatch, tmp_path):
    """Keep Devklean BT tests away from the real /tmp and process list.

    ``localnet.sh`` writes to ``/tmp/one`` and so on, and the localnet rule
    asks whether a ``node-subtensor`` process is running. Tests point the
    localnet root at their own directory and report no running node unless
    they inject something else.
    """
    monkeypatch.setattr(
        "devklean.ecosystems.bittensor.locations.LOCALNET_TMP_ROOT", str(tmp_path / "tmp")
    )
    monkeypatch.setattr(
        "devklean.ecosystems.bittensor.processes.running_node_pids", lambda proc="/proc": set()
    )


@pytest.fixture
def utc_timezone(monkeypatch):
    """Pin the local timezone to UTC for deterministic timestamp formatting.

    ``time.tzset()`` only exists on Unix, so the calls are guarded for Windows.
    """
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    yield
    monkeypatch.undo()
    if hasattr(time, "tzset"):
        time.tzset()


@pytest.fixture
def fake_trash(monkeypatch):
    """Replace ``send2trash`` with a deterministic, OS-independent fake.

    Unit tests must not depend on the real native trash (that platform
    dependence is exactly what broke CI on macOS/Windows). This records each
    trashed path and removes it from disk, so ``send2trash``-was-called and
    "the original no longer exists" assertions both hold on every platform.
    Returns the list of paths the strategy asked to trash.
    """
    trashed: list[str] = []

    def _fake_send2trash(path) -> None:
        target = Path(os.fspath(path))
        trashed.append(str(target))
        if not target.exists():
            raise OSError(f"File not found: {target}")
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()

    monkeypatch.setattr("devklean.deletion.trash.send2trash", _fake_send2trash)
    return trashed


@pytest.fixture
def sample_tree(tmp_path: Path) -> Path:
    """A temporary project tree with common cleanable directories."""
    root = tmp_path / "project"
    root.mkdir()

    # Top-level targets
    node_modules = root / "node_modules"
    node_modules.mkdir()
    (node_modules / "package.json").write_text("{}")

    venv = root / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /usr/bin/python3")

    # Nested target (should be discovered independently)
    nested = root / "apps" / "web"
    nested.mkdir(parents=True)
    nested_cache = nested / "__pycache__"
    nested_cache.mkdir()
    (nested_cache / "module.cpython-312.pyc").write_bytes(b"\x00" * 512)

    # Non-target directory (should be ignored)
    src = root / "src"
    src.mkdir()
    (src / "main.py").write_text("print('hello')")

    return root


@pytest.fixture
def empty_tree(tmp_path: Path) -> Path:
    """An empty temporary directory with no cleanable targets."""
    root = tmp_path / "empty"
    root.mkdir()
    return root
