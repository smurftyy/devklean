"""MCP server over the in-memory client. Skipped where the MCP SDK is absent
(Python < 3.10, or installed without the ``mcp`` extra)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

mcp = pytest.importorskip("mcp")

import anyio  # noqa: E402
from mcp import Client  # noqa: E402

from devklean.mcp.server import create_server  # noqa: E402
from mcp_helpers import ids_by_type, make_adapter, make_workspace  # noqa: E402

READ_ONLY_TOOLS = {"scan", "explain", "analyze", "doctor", "history"}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return make_workspace(tmp_path)


def _run(fn):
    return anyio.run(fn)


def test_every_tool_has_annotations(workspace: Path) -> None:
    server = create_server(make_adapter(workspace))

    async def main():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in _run(main)}
    assert set(tools) == READ_ONLY_TOOLS | {"clean"}
    for name in READ_ONLY_TOOLS:
        annotations = tools[name].annotations
        assert annotations is not None
        assert annotations.read_only_hint is True
        assert annotations.open_world_hint is False
        assert tools[name].title
    clean = tools["clean"].annotations
    assert clean is not None
    assert clean.read_only_hint is False
    assert clean.destructive_hint is True
    assert clean.idempotent_hint is False
    assert clean.open_world_hint is False
    clean_args = tools["clean"].input_schema["properties"]
    assert "path" not in clean_args
    assert "approval" not in clean_args
    assert set(clean_args) == {"scan_id", "item_ids", "dry_run", "confirm", "compress"}


def test_scan_then_dry_run_clean(workspace: Path, fake_trash: list) -> None:
    server = create_server(make_adapter(workspace))

    async def main():
        async with Client(server) as client:
            scan = await client.call_tool("scan", {"path": str(workspace)})
            assert scan.is_error is False
            payload = scan.structured_content
            plan = await client.call_tool(
                "clean",
                {
                    "scan_id": payload["scan_id"],
                    "item_ids": [i["item_id"] for i in payload["items"]],
                },
            )
            return plan

    plan = _run(main)
    assert plan.is_error is False
    assert plan.structured_content["dry_run"] is True
    assert fake_trash == []


def test_scope_error_is_a_tool_error(workspace: Path, tmp_path: Path) -> None:
    server = create_server(make_adapter(workspace))

    async def main():
        async with Client(server) as client:
            return await client.call_tool("scan", {"path": str(tmp_path)})

    result = _run(main)
    assert result.is_error is True
    assert "outside the allowed roots" in result.content[0].text


def test_real_clean_requires_confirm(workspace: Path, fake_trash: list) -> None:
    server = create_server(make_adapter(workspace))

    async def main():
        async with Client(server) as client:
            scan = (await client.call_tool("scan", {"path": str(workspace)})).structured_content
            return await client.call_tool(
                "clean",
                {
                    "scan_id": scan["scan_id"],
                    "item_ids": [ids_by_type(scan)["node_modules"]],
                    "dry_run": False,
                },
            )

    result = _run(main)
    assert result.is_error is True
    assert "confirm=true" in result.content[0].text
    assert fake_trash == []


def test_real_clean_with_confirm_moves_to_trash(workspace: Path, fake_trash: list) -> None:
    server = create_server(make_adapter(workspace))

    async def main():
        async with Client(server) as client:
            scan = (await client.call_tool("scan", {"path": str(workspace)})).structured_content
            return await client.call_tool(
                "clean",
                {
                    "scan_id": scan["scan_id"],
                    "item_ids": [ids_by_type(scan)["node_modules"]],
                    "dry_run": False,
                    "confirm": True,
                },
            )

    result = _run(main)
    assert result.is_error is False
    target = os.path.realpath(str(workspace / "app" / "node_modules"))
    assert result.structured_content["moved"] == [target]
    assert fake_trash == [target]


def _elicitation_client(server, answer: str, asked: list, mode: str = "legacy"):
    from mcp.types import ElicitResult

    async def handle(context, params):
        asked.append(params.message)
        if answer == "accept":
            return ElicitResult(action="accept", content={"move_to_trash": True})
        return ElicitResult(action=answer)

    return Client(server, elicitation_callback=handle, mode=mode)


CLIENT_MODES = ["legacy", "auto"]


@pytest.mark.parametrize("mode", CLIENT_MODES)
@pytest.mark.parametrize("answer", ["decline", "cancel"])
def test_elicitation_refusal_moves_nothing(
    workspace: Path, fake_trash: list, answer: str, mode: str
) -> None:
    server = create_server(make_adapter(workspace))
    asked: list = []

    async def main():
        async with _elicitation_client(server, answer, asked, mode) as client:
            scan = (await client.call_tool("scan", {"path": str(workspace)})).structured_content
            return await client.call_tool(
                "clean",
                {
                    "scan_id": scan["scan_id"],
                    "item_ids": [ids_by_type(scan)["node_modules"]],
                    "dry_run": False,
                    "confirm": True,
                },
            )

    result = _run(main)
    assert result.is_error is True
    assert "did not approve" in result.content[0].text
    assert len(asked) == 1
    assert fake_trash == []


@pytest.mark.parametrize("mode", CLIENT_MODES)
def test_elicitation_accept_moves_to_trash(workspace: Path, fake_trash: list, mode: str) -> None:
    server = create_server(make_adapter(workspace))
    asked: list = []

    async def main():
        async with _elicitation_client(server, "accept", asked, mode) as client:
            scan = (await client.call_tool("scan", {"path": str(workspace)})).structured_content
            return await client.call_tool(
                "clean",
                {
                    "scan_id": scan["scan_id"],
                    "item_ids": [ids_by_type(scan)[".venv"]],
                    "dry_run": False,
                    "confirm": True,
                },
            )

    result = _run(main)
    assert result.is_error is False
    assert len(asked) == 1
    assert "to the trash" in asked[0]
    assert len(fake_trash) == 1
