"""MCP ``bittensor_scan`` tool, offered only with ``devklean-mcp --bittensor``.
Skipped where the MCP SDK is absent."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

mcp = pytest.importorskip("mcp")

import anyio  # noqa: E402
from mcp import Client  # noqa: E402

from bittensor_helpers import (  # noqa: E402
    COLDKEY_BYTES,
    ENV_VARS,
    make_home,
    make_subtensor_checkout,
)
from devklean.ecosystems.base import Action, Finding  # noqa: E402
from devklean.ecosystems.bittensor import cli as bt_cli  # noqa: E402
from devklean.mcp import cli as mcp_cli  # noqa: E402
from devklean.mcp.server import create_server  # noqa: E402
from devklean.signatures.registry import RiskLevel  # noqa: E402
from mcp_helpers import make_adapter, make_workspace  # noqa: E402


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    home = make_home(tmp_path)
    # expanduser("~") reads HOME on POSIX and USERPROFILE on Windows.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    return home


@pytest.fixture
def docker_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    image = Finding(
        rule_id="bt.docker-image",
        path="docker://image/ghcr.io/raofoundation/subtensor:latest",
        label="subtensor Docker image",
        kind="docker-image",
        action=Action.REPORT,
        risk=RiskLevel.MEDIUM,
        size=1000,
        reason="test",
        regenerate="test",
    )

    def fake_docker_findings():
        calls.append(1)
        return [image], ""

    monkeypatch.setattr(bt_cli, "docker_findings", fake_docker_findings)
    return calls


def _tools(server) -> dict:
    async def main():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    return {tool.name: tool for tool in anyio.run(main)}


def _call(server, arguments: dict, tool: str = "bittensor_scan") -> dict:
    async def main():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    result = anyio.run(main)
    assert not result.is_error
    return result.structured_content


def test_tool_is_absent_by_default(tmp_path: Path) -> None:
    server = create_server(make_adapter(make_workspace(tmp_path)))
    tools = _tools(server)
    assert "bittensor_scan" not in tools
    assert "bittensor_doctor" not in tools


def test_tool_is_read_only(tmp_path: Path) -> None:
    server = create_server(make_adapter(make_workspace(tmp_path)), bittensor=True)
    tool = _tools(server)["bittensor_scan"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.open_world_hint is False
    assert set(tool.input_schema["properties"]) == {"docker"}


def test_scan_reports_findings_and_changes_nothing(
    tmp_path: Path, home: Path, docker_calls: list[int]
) -> None:
    before = sorted(str(p) for p in home.rglob("*"))
    server = create_server(make_adapter(make_workspace(tmp_path)), bittensor=True)

    payload = _call(server, {})

    assert payload["schema"] == "devklean-bt/1"
    assert payload["home"] == str(home)
    assert payload["docker"] == {"checked": True, "note": ""}
    rules = {f["rule_id"] for f in payload["findings"]}
    assert "bt.runtime-cache" in rules
    assert "bt.docker-image" in rules
    wallets = [f for f in payload["findings"] if f["action"] == "protected"]
    assert wallets
    assert docker_calls == [1]
    assert sorted(str(p) for p in home.rglob("*")) == before


def test_docker_can_be_skipped(tmp_path: Path, home: Path, docker_calls: list[int]) -> None:
    server = create_server(make_adapter(make_workspace(tmp_path)), bittensor=True)

    payload = _call(server, {"docker": False})

    assert payload["docker"]["checked"] is False
    assert docker_calls == []
    assert all(not f["path"].startswith("docker://") for f in payload["findings"])


def test_subtensor_checkouts_are_found_under_the_allowed_roots(
    tmp_path: Path, home: Path, docker_calls: list[int]
) -> None:
    workspace = make_workspace(tmp_path)
    checkout = make_subtensor_checkout(workspace)
    server = create_server(make_adapter(workspace), bittensor=True)

    payload = _call(server, {"docker": False})

    paths = {f["path"] for f in payload["findings"] if f["rule_id"] == "bt.subtensor-target"}
    assert paths == {os.path.realpath(checkout / "target")}


def test_cli_flag_is_parsed() -> None:
    assert mcp_cli.build_parser().parse_args(["--bittensor"]).bittensor is True
    assert mcp_cli.build_parser().parse_args([]).bittensor is False


def test_doctor_tool_is_read_only(tmp_path: Path) -> None:
    server = create_server(make_adapter(make_workspace(tmp_path)), bittensor=True)
    tool = _tools(server)["bittensor_doctor"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.open_world_hint is False
    assert set(tool.input_schema.get("properties", {})) == set()


def test_doctor_reports_without_key_contents(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from devklean.ecosystems.bittensor import wallet_check

    monkeypatch.setattr(wallet_check, "_disk_issue", lambda node_base: [])
    coldkey = next(home.rglob("coldkey"))
    coldkey.write_bytes(COLDKEY_BYTES)
    before = sorted(str(p) for p in home.rglob("*"))
    server = create_server(make_adapter(make_workspace(tmp_path)), bittensor=True)

    payload = _call(server, {}, tool="bittensor_doctor")

    assert payload["schema"] == "devklean-bt-doctor/1"
    assert payload["home"] == str(home)
    assert "coldkey_unencrypted" in {i["code"] for i in payload["issues"]}
    assert COLDKEY_BYTES.decode() not in str(payload)
    assert coldkey.read_bytes() == COLDKEY_BYTES
    assert sorted(str(p) for p in home.rglob("*")) == before
