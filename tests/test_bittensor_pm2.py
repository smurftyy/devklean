"""Devklean BT: pm2 logs (rotated archives opt-in, live logs report only)."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from bittensor_helpers import ENV_VARS, write
from devklean.ecosystems.base import Action
from devklean.ecosystems.bittensor.cli import run
from devklean.ecosystems.bittensor.detect import discover, select_for_clean

ROTATED = (
    "miner-out__2026-12-01_00-00-00.log",
    "miner-error__2026-12-01_00-00-00.log.gz",
    "miner-out.log.1",
    "miner-out.log.2.gz",
    "miner-error.log-20261201",
    "miner-error.log-2026120114.gz",
)
LIVE = ("miner-out.log", "miner-error.log", "validator-out-0.log", "x__y-out.log")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("NO_COLOR", "1")


def make_pm2(pm2_home: Path, logs: Path | None = None) -> Path:
    logs = logs or pm2_home / "logs"
    for name in ROTATED + LIVE:
        write(logs / name)
    write(pm2_home / "pm2.log")
    write(pm2_home / "pm2__2026-12-01_00-00-00.log")
    write(pm2_home / "agent.log.1")
    write(pm2_home / "dump.pm2", "[]")
    write(pm2_home / "module_conf.json", "{}")
    write(pm2_home / "other.log.1")
    return logs


def pm2_findings(home: Path, env: dict[str, str] | None = None) -> dict[str, object]:
    found = discover(home=str(home), env=env or {}, tmp_root=str(home / "no-tmp"))
    return {os.path.basename(f.path): f for f in found if f.rule_id.startswith("bt.pm2")}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    make_pm2(home / ".pm2")
    return home


def test_rotated_archives_are_opt_in(home: Path) -> None:
    found = pm2_findings(home)
    for name in ROTATED + ("pm2__2026-12-01_00-00-00.log", "agent.log.1"):
        f = found[name]
        assert f.rule_id == "bt.pm2-rotated-log", name
        assert f.action is Action.OPT_IN
        assert f.opt_in == "pm2-logs"
        assert f.is_file


def test_live_logs_are_report_only_with_flush_hint(home: Path) -> None:
    found = pm2_findings(home)
    for name in LIVE + ("pm2.log",):
        assert found[name].rule_id == "bt.pm2-log", name
        assert found[name].action is Action.REPORT
    assert "`pm2 flush miner`" in found["miner-out.log"].reason
    assert "`pm2 flush validator`" in found["validator-out-0.log"].reason
    assert "`pm2 flush` with no app name" in found["pm2.log"].reason


def test_pm2_state_files_are_not_offered(home: Path) -> None:
    found = pm2_findings(home)
    assert not {"dump.pm2", "module_conf.json", "other.log.1"} & set(found)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="symlinks need privileges")
def test_symlinks_are_skipped(home: Path, tmp_path: Path) -> None:
    outside = write(tmp_path / "keep.log.1")
    os.symlink(outside, home / ".pm2" / "logs" / "linked.log.1")
    assert "linked.log.1" not in pm2_findings(home)


def test_env_overrides(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    pm2_home = tmp_path / "custom-pm2"
    logs = make_pm2(pm2_home, tmp_path / "custom-logs")
    daemon = write(tmp_path / "daemon.log")
    env = {
        "PM2_HOME": str(pm2_home),
        "PM2_DEFAULT_LOG_PATH": str(logs),
        "PM2_LOG_FILE_PATH": str(daemon),
    }
    found = pm2_findings(home, env)
    assert found["miner-out.log.1"].path == str(logs / "miner-out.log.1")
    assert found["daemon.log"].rule_id == "bt.pm2-log"
    assert found["pm2__2026-12-01_00-00-00.log"].action is Action.OPT_IN


def test_no_pm2_no_findings(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    assert pm2_findings(home) == {}


def test_select_for_clean_needs_the_group(home: Path) -> None:
    found = discover(home=str(home), env={}, tmp_root=str(home / "no-tmp"))
    assert not [f for f in select_for_clean(found) if f.rule_id.startswith("bt.pm2")]
    chosen = {f.rule_id for f in select_for_clean(found, ["pm2-logs"])}
    assert "bt.pm2-rotated-log" in chosen
    assert "bt.pm2-log" not in chosen


def test_clean_moves_rotated_and_keeps_live_logs(home: Path, fake_trash: list[str]) -> None:
    out = io.StringIO()
    code = run(["clean", "--yes", "--include", "pm2-logs"], home=str(home), out=out)
    assert code == 0
    moved = {os.path.basename(p) for p in fake_trash}
    assert moved == set(ROTATED) | {"pm2__2026-12-01_00-00-00.log", "agent.log.1"}
    for name in LIVE:
        assert (home / ".pm2" / "logs" / name).is_file()
    assert (home / ".pm2" / "pm2.log").is_file()
    assert (home / ".pm2" / "dump.pm2").is_file()


def test_text_report_collapses_long_groups(home: Path) -> None:
    out = io.StringIO()
    assert run(["scan", "--no-docker"], home=str(home), out=out) == 0
    text = out.getvalue()
    assert "... and 5 more (pm2 rotated log)" in text
    assert "[--include pm2-logs]" in text


def test_json_lists_every_item(home: Path) -> None:
    out = io.StringIO()
    assert run(["scan", "--json", "--no-docker"], home=str(home), out=out) == 0
    rules = [f["rule_id"] for f in json.loads(out.getvalue())["findings"]]
    assert rules.count("bt.pm2-rotated-log") == 8


def test_rules_table_lists_pm2() -> None:
    out = io.StringIO()
    assert run(["rules"], out=out) == 0
    assert "bt.pm2-rotated-log" in out.getvalue()
    assert "bt.pm2-log" in out.getvalue()
