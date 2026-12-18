"""Devklean BT: subtensor localnet state and node chain data."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from bittensor_helpers import ENV_VARS, make_home, write
from devklean.ecosystems.base import Action
from devklean.ecosystems.bittensor import discover, processes, resolve, select_for_clean
from devklean.ecosystems.bittensor.guard import BittensorSafetyValidator
from devklean.ecosystems.bittensor.locations import default_node_base

posix_only = pytest.mark.skipif(sys.platform.startswith("win"), reason="localnet is bash-only")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for var in (*ENV_VARS, "LOCALNET_PID_FILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    # Windows resolves the node base path from LOCALAPPDATA; never the real one.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


def make_localnet(tmp_root: Path, node: str = "one") -> Path:
    """What ``localnet.sh`` leaves in ``/tmp/<node>`` after a run."""
    chain = tmp_root / node / "chains" / "bittensor"
    write(chain / "db" / "full" / "000123.sst", b"c" * 8192)
    write(chain / "db" / "full" / "CURRENT", "MANIFEST-000001")
    write(chain / "network" / "secret_ed25519", b"k" * 32)
    write(chain / "keystore" / "6175726180", '"0xdev"')
    return chain / "db"


def localnet(findings):
    return [f for f in findings if f.rule_id == "bt.localnet-state"]


# --- locations ---------------------------------------------------------------


def test_default_node_base_per_platform(tmp_path):
    home = str(tmp_path)
    assert default_node_base(home, {}, "linux") == os.path.join(
        home, ".local", "share", "node-subtensor"
    )
    # An absolute path on the machine running the tests ("/data/x" has no drive,
    # so Windows does not treat it as absolute).
    data = str(tmp_path / "data")
    assert default_node_base(home, {"XDG_DATA_HOME": data}, "linux") == os.path.join(
        data, "node-subtensor"
    )
    # A relative XDG_DATA_HOME is ignored, as the directories crate does.
    assert default_node_base(home, {"XDG_DATA_HOME": "rel"}, "linux") == os.path.join(
        home, ".local", "share", "node-subtensor"
    )
    assert default_node_base(home, {}, "darwin") == os.path.join(
        home, "Library", "Application Support", "node-subtensor"
    )
    assert default_node_base(home, {"LOCALAPPDATA": "C:/L"}, "win32") == os.path.join(
        "C:/L", "node-subtensor", "data"
    )


def test_localnet_dirs_follow_tmp_root_and_skip_windows(tmp_path):
    loc = resolve(str(tmp_path), {}, platform="linux", tmp_root=str(tmp_path / "t"))
    assert loc.localnet_dirs == tuple(str(tmp_path / "t" / n) for n in ("one", "two", "three"))
    assert loc.localnet_pid_file == str(tmp_path / "t" / "subtensor-localnet.pids")
    assert resolve(str(tmp_path), {}, platform="win32").localnet_dirs == ()


def test_localnet_pid_file_override(tmp_path):
    loc = resolve(str(tmp_path), {"LOCALNET_PID_FILE": "/x/pids"}, platform="linux")
    assert loc.localnet_pid_file == "/x/pids"


# --- detection ---------------------------------------------------------------


@posix_only
def test_localnet_db_is_opt_in_when_no_node_runs(tmp_path):
    tmp_root = tmp_path / "t"
    db = make_localnet(tmp_root)
    found = localnet(discover(home=str(tmp_path / "home"), tmp_root=str(tmp_root), node_pids=set))
    assert [f.path for f in found] == [str(db)]
    assert found[0].action is Action.OPT_IN
    assert found[0].opt_in == "localnet"
    assert found[0].size >= 8192


@posix_only
def test_only_the_db_directory_is_offered(tmp_path):
    tmp_root = tmp_path / "t"
    make_localnet(tmp_root, "one")
    make_localnet(tmp_root, "two")
    found = localnet(discover(home=str(tmp_path / "home"), tmp_root=str(tmp_root), node_pids=set))
    assert sorted(
        os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(f.path)))) for f in found
    ) == ["one", "two"]
    for f in found:
        assert f.path.endswith(os.path.join("chains", "bittensor", "db"))


@posix_only
@pytest.mark.parametrize(
    ("pids", "phrase"),
    [({4242}, "is running"), (None, "could not read the process list")],
)
def test_localnet_db_is_report_only_while_a_node_may_run(tmp_path, pids, phrase):
    tmp_root = tmp_path / "t"
    make_localnet(tmp_root)
    found = localnet(
        discover(home=str(tmp_path / "home"), tmp_root=str(tmp_root), node_pids=lambda: pids)
    )
    assert len(found) == 1
    assert found[0].action is Action.REPORT
    assert found[0].opt_in == ""
    assert phrase in found[0].reason
    assert select_for_clean(found, ["localnet"]) == []


@posix_only
def test_process_check_is_skipped_without_localnet_dirs(tmp_path):
    calls = []

    def pids():
        calls.append(1)
        return set()

    discover(home=str(tmp_path / "home"), tmp_root=str(tmp_path / "t"), node_pids=pids)
    assert calls == []


@posix_only
def test_unrelated_tmp_directories_are_ignored(tmp_path):
    tmp_root = tmp_path / "t"
    write(tmp_root / "one" / "notes.txt", "not a chain")
    write(tmp_root / "two" / "chains" / "other" / "db" / "x", b"x")
    found = localnet(discover(home=str(tmp_path / "home"), tmp_root=str(tmp_root), node_pids=set))
    assert found == []


@posix_only
def test_symlinked_localnet_dir_is_ignored(tmp_path):
    real = tmp_path / "elsewhere"
    make_localnet(real)
    tmp_root = tmp_path / "t"
    tmp_root.mkdir()
    os.symlink(real / "one", tmp_root / "one")
    found = localnet(discover(home=str(tmp_path / "home"), tmp_root=str(tmp_root), node_pids=set))
    assert found == []


def test_node_base_is_report_only(tmp_path):
    home = make_home(tmp_path)
    base = Path(resolve(str(home)).node_base)
    write(base / "chains" / "bittensor" / "db" / "full" / "1.sst", b"z" * 4096)
    found = [f for f in discover(home=str(home)) if f.rule_id == "bt.node-chain-data"]
    assert [f.path for f in found] == [str(base)]
    assert found[0].action is Action.REPORT
    assert select_for_clean(found, ["localnet", "builds"]) == []


def test_node_base_without_chains_is_ignored(tmp_path):
    home = make_home(tmp_path)
    write(Path(resolve(str(home)).node_base) / "something", "x")
    assert not [f for f in discover(home=str(home)) if f.rule_id == "bt.node-chain-data"]


# --- guard -------------------------------------------------------------------


@posix_only
def test_guard_refuses_localnet_while_a_node_runs(tmp_path):
    tmp_root = tmp_path / "t"
    db = make_localnet(tmp_root)
    loc = resolve(str(tmp_path / "home"), {}, tmp_root=str(tmp_root))
    running = BittensorSafetyValidator(loc, node_pids=lambda: {99})
    unknown = BittensorSafetyValidator(loc, node_pids=lambda: None)
    idle = BittensorSafetyValidator(loc, node_pids=set)
    assert running.validate(str(db)).rule == "localnet_node_running"
    assert unknown.validate(str(db)).rule == "localnet_node_unknown"
    assert idle.validate(str(db)) is None


@posix_only
def test_guard_checks_processes_at_validation_time(tmp_path):
    """A node started after the scan still blocks the delete."""
    tmp_root = tmp_path / "t"
    db = make_localnet(tmp_root)
    loc = resolve(str(tmp_path / "home"), {}, tmp_root=str(tmp_root))
    state: dict[str, set[int]] = {"pids": set()}
    validator = BittensorSafetyValidator(loc, node_pids=lambda: state["pids"])
    assert validator.validate(str(db)) is None
    state["pids"] = {1234}
    assert validator.validate(str(db)).rule == "localnet_node_running"


def test_guard_ignores_processes_outside_localnet(tmp_path):
    home = make_home(tmp_path)
    loc = resolve(str(home), tmp_root=str(tmp_path / "t"))
    validator = BittensorSafetyValidator(loc, node_pids=lambda: {1})
    assert validator.validate(loc.runtime_cache) is None


# --- process check -----------------------------------------------------------


def test_from_proc_matches_node_subtensor_only(tmp_path):
    proc = tmp_path / "proc"
    write(proc / "10" / "comm", "node-subtensor\n")
    write(proc / "11" / "comm", "python3\n")
    write(proc / "12" / "comm", "node-subtensor-x\n")
    write(proc / "self" / "comm", "node-subtensor\n")
    (proc / "13").mkdir()  # exited between listdir and open
    assert processes._from_proc(str(proc)) == {10}


def test_from_proc_unreadable_returns_none(tmp_path):
    assert processes._from_proc(str(tmp_path / "missing")) is None


def _fake_run(stdout: str, returncode: int = 0):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr="")

    return run


def test_from_ps_parses_linux_and_macos_output(monkeypatch):
    out = "  1 launchd\n 77 /usr/local/bin/node-subtensor\n 78 node-subtensor\n 79 zsh\n"
    monkeypatch.setattr(processes.subprocess, "run", _fake_run(out))
    assert processes._from_ps() == {77, 78}


def test_from_ps_failure_returns_none(monkeypatch):
    monkeypatch.setattr(processes.subprocess, "run", _fake_run("", returncode=1))
    assert processes._from_ps() is None

    def boom(*args, **kwargs):
        raise FileNotFoundError("ps")

    monkeypatch.setattr(processes.subprocess, "run", boom)
    assert processes._from_ps() is None
