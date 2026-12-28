"""Devklean BT: installed tool versions shown by ``devklean-bt doctor``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from devklean.ecosystems.bittensor import tool_versions
from devklean.ecosystems.bittensor.cli import doctor_report
from devklean.ecosystems.bittensor.tool_versions import VALIDATED, differs, installed


@pytest.fixture(autouse=True)
def _no_local_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool_versions, "_local_version", lambda package: None)


def make_btcli_env(tmp_path: Path, versions: dict[str, str]) -> Path:
    prefix = tmp_path / "venv"
    site = prefix / "lib" / "python3.12" / "site-packages"
    for package, version in versions.items():
        dist = site / f"{package.replace('-', '_')}-{version}.dist-info"
        dist.mkdir(parents=True)
        (dist / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n", encoding="utf-8"
        )
    script = prefix / "bin" / "btcli"
    script.parent.mkdir(parents=True)
    script.write_text(f"#!{prefix / 'bin' / 'python3'}\nimport sys\n", encoding="utf-8")
    return script


def make_pm2(tmp_path: Path, version: str) -> Path:
    package = tmp_path / "node_modules" / "pm2"
    (package / "bin").mkdir(parents=True)
    (package / "package.json").write_text(
        json.dumps({"name": "pm2", "version": version}), encoding="utf-8"
    )
    script = package / "bin" / "pm2"
    script.write_text("#!/usr/bin/env node\n", encoding="utf-8")
    return script


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX venv layout")
def test_versions_from_the_btcli_environment_and_pm2_package(tmp_path: Path) -> None:
    btcli = make_btcli_env(tmp_path, {"bittensor": "11.3.11", "bittensor-cli": "9.24.0"})
    pm2 = make_pm2(tmp_path, "7.1.4")
    if not sys.platform.startswith("win"):
        link = tmp_path / "bin-pm2"
        os.symlink(pm2, link)
        pm2 = link
    paths = {"btcli": str(btcli), "pm2": str(pm2)}
    found = installed(paths.get)
    assert found == {
        "bittensor": "11.3.11",
        "bittensor-cli": "9.24.0",
        "async-substrate-interface": None,
        "pm2": "7.1.4",
    }


def test_nothing_installed() -> None:
    assert installed(lambda name: None) == {name: None for name in VALIDATED}


def test_a_script_without_a_shebang_is_ignored(tmp_path: Path) -> None:
    script = tmp_path / "btcli"
    script.write_bytes(b"MZ\x90\x00binary")
    assert installed({"btcli": str(script)}.get)["bittensor"] is None


def test_a_package_json_for_another_tool_is_ignored(tmp_path: Path) -> None:
    script = make_pm2(tmp_path, "1.0.0")
    (script.parent.parent / "package.json").write_text('{"name": "other", "version": "1.0.0"}')
    assert installed({"pm2": str(script)}.get)["pm2"] is None


def test_differs_compares_major_and_minor() -> None:
    assert not differs("bittensor", "11.3.2")
    assert differs("bittensor", "11.4.0")
    assert differs("pm2", "6.0.8")
    assert not differs("pm2", None)


def test_doctor_report_lists_tools(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    payload = doctor_report(str(home), which=lambda name: None)
    tools = payload["tools"]
    assert isinstance(tools, dict)
    assert tools["pm2"] == {"installed": None, "checked_against": "7.1.4"}
