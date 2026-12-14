"""MCP adapter: tool behaviour over devklean internals (no MCP SDK needed)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from devklean.mcp.adapter import CleanLimits, CleanRefusedError
from devklean.mcp.registry import ScanNotFoundError, ScanRegistry
from devklean.mcp.roots import ScopeError
from mcp_helpers import ids_by_type, make_adapter, make_workspace, symlink_or_skip


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return make_workspace(tmp_path)


def _real(path: Path) -> str:
    return os.path.realpath(str(path))


# --------------------------------------------------------------------- scan


def test_scan_matches_cli_payload_and_adds_ids(workspace: Path) -> None:
    payload = make_adapter(workspace).scan(str(workspace))

    assert payload["version"] == "1.0"
    assert payload["root"] == _real(workspace)
    assert payload["summary"]["count"] == 2
    assert payload["scan_id"].startswith("scan_")
    assert payload["expires_at"]
    types = {item["type"] for item in payload["items"]}
    assert types == {"node_modules", ".venv"}
    for item in payload["items"]:
        assert item["item_id"].startswith("item_")
        assert item["regenerate_command"]
        assert item["path"].startswith(_real(workspace))


def test_scan_outside_roots_is_refused(workspace: Path, tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    with pytest.raises(ScopeError):
        make_adapter(workspace).scan(str(tmp_path / "elsewhere"))


def test_scan_omits_symlinked_target_outside_roots(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (outside / "secret").mkdir(parents=True)
    (outside / "secret" / "data.bin").write_bytes(b"x" * 1024)
    (workspace / "via_link").mkdir()
    symlink_or_skip(workspace / "via_link" / "node_modules", outside)
    adapter = make_adapter(workspace)

    payload = adapter.scan(str(workspace))
    linked = os.path.join(_real(workspace), "via_link", "node_modules")
    assert linked not in [item["path"] for item in payload["items"]]
    assert payload["summary"]["count"] == 2

    analysis = adapter.analyze(str(workspace))
    reported = [entry["path"] for entry in analysis["recognized"]]
    reported += [entry["path"] for entry in analysis["unrecognized"]]
    assert linked not in reported


def test_scan_empty_directory(workspace: Path) -> None:
    (workspace / "empty").mkdir()
    payload = make_adapter(workspace).scan("empty")

    assert payload["items"] == []
    assert payload["summary"]["count"] == 0


# ------------------------------------------------------ explain / analyze


def test_explain_recognized(workspace: Path) -> None:
    result = make_adapter(workspace).explain("app/node_modules")

    assert result["matched"] is True
    assert result["dir_name"] == "node_modules"
    assert result["risk"] in {"low", "medium", "high"}
    assert 0 < result["confidence"] <= 1


def test_explain_unrecognized_gives_no_verdict(workspace: Path) -> None:
    result = make_adapter(workspace).explain("app")

    assert result["matched"] is False
    assert "risk" not in result


def test_analyze_report(workspace: Path) -> None:
    result = make_adapter(workspace).analyze(str(workspace))

    assert 0 <= result["health"]["score"] <= 100
    assert {c["type"] for c in result["recognized"]} == {"node_modules", ".venv"}
    for candidate in result["recognized"]:
        assert "staleness" in candidate
        assert "regenerate_command" in candidate
    assert result["unrecognized"] == []


# ------------------------------------------------------- doctor / history


def test_doctor_reports_without_removing(workspace: Path) -> None:
    adapter = make_adapter(workspace)
    healthy = adapter.doctor()
    assert healthy["healthy"] is True
    assert healthy["corrupt_records"] == []

    metadata_dir = workspace.parent / "metadata"
    metadata_dir.mkdir()
    broken = metadata_dir / "broken.json"
    broken.write_text("{not json")

    report = adapter.doctor()
    assert report["healthy"] is False
    assert report["corrupt_records"][0]["file"] == "broken.json"
    assert broken.exists()


def test_history_empty_and_limit_validation(workspace: Path) -> None:
    adapter = make_adapter(workspace)

    assert adapter.history()["operations"] == []
    with pytest.raises(ValueError):
        adapter.history(0)


# -------------------------------------------------------------------- clean


def test_clean_dry_run_moves_nothing(workspace: Path, fake_trash: list) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    ids = [item["item_id"] for item in scan["items"]]

    plan = adapter.clean(scan["scan_id"], ids)

    assert plan["dry_run"] is True
    assert plan["summary"]["count"] == 2
    assert fake_trash == []
    assert (workspace / "app" / "node_modules").is_dir()


def test_clean_moves_to_trash_and_records_history(workspace: Path, fake_trash: list) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    node_modules = ids_by_type(scan)["node_modules"]

    result = adapter.clean(scan["scan_id"], [node_modules], dry_run=False)

    target = _real(workspace / "app" / "node_modules")
    assert result["moved"] == [target]
    assert result["failed"] == []
    assert fake_trash == [target]
    assert not os.path.exists(target)
    assert (workspace / "app" / ".venv").is_dir()

    history = adapter.history()
    assert history["summary"]["count"] == 1
    assert history["operations"][0]["item_count"] == 1


def test_clean_deduplicates_ids(workspace: Path, fake_trash: list) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    item_id = ids_by_type(scan)[".venv"]

    plan = adapter.clean(scan["scan_id"], [item_id, item_id])

    assert plan["summary"]["count"] == 1


def test_clean_refuses_expired_scan(workspace: Path) -> None:
    now = [5000.0]
    adapter = make_adapter(workspace, registry=ScanRegistry(ttl_seconds=10, clock=lambda: now[0]))
    scan = adapter.scan(str(workspace))
    now[0] += 11

    with pytest.raises(ScanNotFoundError):
        adapter.clean(scan["scan_id"], [scan["items"][0]["item_id"]])


def test_clean_refuses_unknown_and_empty_ids(workspace: Path) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))

    with pytest.raises(CleanRefusedError, match="Unknown item_ids"):
        adapter.clean(scan["scan_id"], ["item_deadbeef"])
    with pytest.raises(CleanRefusedError, match="empty"):
        adapter.clean(scan["scan_id"], [])


def test_clean_refuses_ids_from_another_scan(workspace: Path) -> None:
    adapter = make_adapter(workspace)
    first = adapter.scan(str(workspace))
    second = adapter.scan(str(workspace))

    with pytest.raises(CleanRefusedError, match="Unknown item_ids"):
        adapter.clean(second["scan_id"], [first["items"][0]["item_id"]])


def test_clean_refuses_item_that_disappeared(workspace: Path, fake_trash: list) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    ids = ids_by_type(scan)
    shutil.rmtree(workspace / "app" / ".venv")

    with pytest.raises(CleanRefusedError, match="no longer exists"):
        adapter.clean(scan["scan_id"], [ids[".venv"], ids["node_modules"]], dry_run=False)
    # All-or-nothing: the valid item was not moved either.
    assert fake_trash == []
    assert (workspace / "app" / "node_modules").is_dir()


def test_clean_refuses_item_replaced_by_symlink(
    workspace: Path, tmp_path: Path, fake_trash: list
) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    outside = tmp_path / "precious"
    outside.mkdir()
    shutil.rmtree(workspace / "app" / "node_modules")
    symlink_or_skip(workspace / "app" / "node_modules", outside)

    with pytest.raises(CleanRefusedError, match="symbolic link"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]], dry_run=False)
    assert outside.is_dir()
    assert fake_trash == []


def test_clean_refuses_parent_swapped_for_symlink_escape(
    workspace: Path, tmp_path: Path, fake_trash: list
) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "node_modules").mkdir(parents=True)
    shutil.rmtree(workspace / "app")
    symlink_or_skip(workspace / "app", elsewhere)

    with pytest.raises(CleanRefusedError, match="symbolic link"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]], dry_run=False)
    assert (elsewhere / "node_modules").is_dir()
    assert fake_trash == []


def test_clean_refuses_protected_path(workspace: Path, fake_trash: list) -> None:
    from devklean.deletion.safety import SafetyValidator

    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    protected = _real(workspace / "app" / "node_modules")
    adapter.validator = SafetyValidator(protected_paths=frozenset({protected}))

    with pytest.raises(CleanRefusedError, match="protected system directory"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]], dry_run=False)
    assert fake_trash == []


def test_clean_refuses_item_outside_roots(workspace: Path, tmp_path: Path) -> None:
    from devklean.mcp.roots import AllowedRoots

    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    # The server's scope narrows after the scan (e.g. a restart with new --root).
    (workspace / "other").mkdir()
    adapter.roots = AllowedRoots([str(workspace / "other")])

    with pytest.raises(CleanRefusedError, match="outside the allowed roots"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]])


def test_clean_refuses_size_drift(workspace: Path, monkeypatch, fake_trash: list) -> None:
    from devklean.mcp import adapter as adapter_module

    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    monkeypatch.setattr(adapter_module, "get_dir_size", lambda path: 5 * 1024**3)

    with pytest.raises(CleanRefusedError, match="grew"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]], dry_run=False)
    assert fake_trash == []


def test_clean_allows_small_growth(workspace: Path) -> None:
    adapter = make_adapter(workspace)
    scan = adapter.scan(str(workspace))
    (workspace / "app" / "node_modules" / "extra.js").write_text("x" * 4096)

    plan = adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]])
    assert plan["summary"]["count"] == 1


def test_clean_refuses_too_many_items(workspace: Path) -> None:
    adapter = make_adapter(workspace, limits=CleanLimits(max_items=1))
    scan = adapter.scan(str(workspace))

    with pytest.raises(CleanRefusedError, match="limit per call"):
        adapter.clean(scan["scan_id"], [item["item_id"] for item in scan["items"]])


def test_clean_refuses_too_many_bytes(workspace: Path) -> None:
    adapter = make_adapter(workspace, limits=CleanLimits(max_bytes=1))
    scan = adapter.scan(str(workspace))

    with pytest.raises(CleanRefusedError, match="limit per call"):
        adapter.clean(scan["scan_id"], [ids_by_type(scan)["node_modules"]])
