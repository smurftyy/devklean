"""Devklean BT: the devklean-bt command line."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import pytest

from bittensor_helpers import (
    COLDKEY_BYTES,
    ENV_VARS,
    make_home,
    make_subtensor_checkout,
    snapshot,
    write,
)
from devklean.ecosystems.bittensor.cli import run


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("NO_COLOR", "1")


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path)


def _run(argv, home, answers=()):
    out, err = io.StringIO(), io.StringIO()
    replies = iter(answers)
    code = run(argv, home=str(home), out=out, err=err, input_fn=lambda _p: next(replies))
    return code, out.getvalue(), err.getvalue()


def test_scan_text_groups_findings(home):
    code, out, _ = _run(["scan"], home)
    assert code == 0
    assert "Safe to clean: 3 item(s)" in out
    assert "Opt-in" in out and "--include model-caches" in out
    assert "Report only" in out and "~/.bittensor/miners" in out
    assert "Protected (never touched)" in out and "~/.bittensor/wallets" in out


def test_scan_is_read_only(home):
    before = snapshot(home)
    _run(["scan"], home)
    _run(["scan", "--json"], home)
    assert snapshot(home) == before


def test_scan_json_payload(home, tmp_path):
    projects = tmp_path / "projects"
    make_subtensor_checkout(projects)
    code, out, _ = _run(["scan", "--json", "--root", str(projects)], home)
    payload = json.loads(out)
    assert code == 0
    assert payload["schema"] == "devklean-bt/1"
    rules = {f["rule_id"] for f in payload["findings"]}
    assert {"bt.runtime-cache", "bt.wallets", "bt.subtensor-target"} <= rules
    assert payload["totals"]["clean"] == 8192 + 2048 + len("debug output")
    wallet = next(f for f in payload["findings"] if f["rule_id"] == "bt.wallets")
    assert wallet["action"] == "protected" and wallet["size"] == 0


def test_clean_dry_run_changes_nothing(home, fake_trash):
    before = snapshot(home)
    code, out, _ = _run(["clean", "--dry-run", "--include", "model-caches"], home)
    assert code == 0
    assert "Would move" in out
    assert fake_trash == []
    assert snapshot(home) == before


def test_clean_moves_only_default_items(home, fake_trash):
    code, out, _ = _run(["clean", "--yes"], home)
    assert code == 0
    moved = {p.replace(str(home), "~").replace(os.sep, "/") for p in fake_trash}
    assert moved == {
        "~/.bittensor/runtime-cache",
        "~/.cache/async-substrate-interface",
        "~/.bittensor/debug.txt",
    }
    assert (home / ".bittensor" / "wallets" / "default" / "coldkey").read_bytes() == COLDKEY_BYTES
    assert (home / ".bittensor" / "miners").is_dir()
    assert (home / ".bittensor" / "debug-export").is_file()
    assert "Moved 3 item(s)" in out


def test_clean_everything_still_leaves_wallets_byte_identical(home, tmp_path, fake_trash):
    projects = tmp_path / "projects"
    make_subtensor_checkout(projects)
    wallets = home / ".bittensor" / "wallets"
    keep = [wallets, home / ".bittensor" / "miners", home / ".bittensor" / "config.yml"]
    before = {str(p): snapshot(p) if p.is_dir() else p.read_bytes() for p in keep}

    argv = ["clean", "--yes", "--root", str(projects)]
    for group in ("exports", "model-caches", "builds"):
        argv += ["--include", group]
    code, _, _ = _run(argv, home)

    assert code == 0
    assert len(fake_trash) == 8
    after = {str(p): snapshot(p) if p.is_dir() else p.read_bytes() for p in keep}
    assert after == before
    assert not (projects / "subtensor" / "target").exists()


def test_clean_prompt_declined(home, fake_trash):
    code, out, _ = _run(["clean"], home, answers=["n"])
    assert code == 1
    assert fake_trash == []
    assert "Nothing was changed" in out


def test_clean_prompt_accepted(home, fake_trash):
    code, _, _ = _run(["clean"], home, answers=["y"])
    assert code == 0
    assert len(fake_trash) == 3


def test_clean_json_requires_yes_or_dry_run(home, fake_trash):
    code, out, err = _run(["clean", "--json"], home)
    assert code == 2
    assert out == ""
    assert "--yes" in err
    assert fake_trash == []


def test_clean_json_payload(home, fake_trash):
    code, out, _ = _run(["clean", "--json", "--yes"], home)
    payload = json.loads(out)
    assert code == 0
    assert payload["schema"] == "devklean-bt/1"
    assert len(payload["moved_to_trash"]) == 3
    assert payload["failed"] == []


def test_planted_key_in_cache_is_refused_and_reported(home, fake_trash):
    write(home / ".bittensor" / "runtime-cache" / "coldkey", "stolen")
    code, out, _ = _run(["clean", "--yes"], home)
    assert code == 1
    assert (home / ".bittensor" / "runtime-cache" / "coldkey").exists()
    assert "contains wallet key material" in out
    assert len(fake_trash) == 2


def test_clean_records_history(home, tmp_path, fake_trash):
    _run(["clean", "--yes"], home)
    records = list((tmp_path / "xdg-data" / "devklean" / "deletions").glob("*.json"))
    assert len(records) == 3


def test_nothing_to_clean(tmp_path, fake_trash):
    empty = tmp_path / "empty-home"
    empty.mkdir()
    code, out, _ = _run(["clean", "--yes"], empty)
    assert code == 0
    assert "Nothing to clean" in out


def test_unknown_include_group_is_rejected(home):
    with pytest.raises(SystemExit):
        _run(["clean", "--include", "wallets"], home)


def test_rules_lists_every_rule():
    out = io.StringIO()
    assert run(["rules", "--json"], out=out) == 0
    rules = {r["rule_id"]: r for r in json.loads(out.getvalue())["rules"]}
    assert rules["bt.wallets"]["action"] == "protected"
    assert rules["bt.runtime-cache"]["action"] == "clean"


def test_module_entry_point_runs():
    result = subprocess.run(
        [sys.executable, "-m", "devklean.ecosystems.bittensor", "rules"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "bt.wallets" in result.stdout
