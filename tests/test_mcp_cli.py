"""``devklean-mcp`` entry point: argument handling and clear failure messages."""

from __future__ import annotations

import builtins
import sys
from pathlib import Path

import pytest

from devklean.mcp import cli


def test_old_python_gets_a_clear_message(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "MIN_PYTHON", (99, 0))

    assert cli.main([]) == 2
    assert "needs Python 3.10 or newer" in capsys.readouterr().err


def test_missing_sdk_gets_install_hint(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "MIN_PYTHON", (3, 0))
    monkeypatch.delitem(sys.modules, "devklean.mcp.server", raising=False)
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "devklean.mcp.server" or name.startswith("mcp"):
            raise ImportError("No module named 'mcp'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert cli.main([]) == 2
    assert 'pip install "devklean[mcp]"' in capsys.readouterr().err


def test_rejects_non_positive_limits(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "MIN_PYTHON", (3, 0))

    assert cli.main(["--max-items", "0"]) == 2
    assert "must be positive" in capsys.readouterr().err


def test_bad_root_is_reported(tmp_path: Path, capsys) -> None:
    pytest.importorskip("mcp")

    assert cli.main(["--root", str(tmp_path / "missing")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_version_flag(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "devklean-mcp" in capsys.readouterr().out
