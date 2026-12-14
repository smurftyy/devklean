"""Devklean BT: locations and detection rules."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bittensor_helpers import ENV_VARS, make_home, make_subtensor_checkout, write
from devklean.ecosystems.base import Action
from devklean.ecosystems.bittensor import discover, resolve, select_for_clean
from devklean.ecosystems.bittensor.locations import configured_wallet_paths


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))


def _by_rule(findings):
    out: dict[str, list] = {}
    for f in findings:
        out.setdefault(f.rule_id, []).append(f)
    return out


# --- locations ---------------------------------------------------------------


def test_resolve_defaults(tmp_path):
    home = str(tmp_path)
    loc = resolve(home, env={})
    assert loc.base == os.path.join(home, ".bittensor")
    assert loc.wallets == os.path.join(home, ".bittensor", "wallets")
    assert loc.runtime_cache == os.path.join(home, ".bittensor", "runtime-cache")
    assert loc.substrate_cache == os.path.join(home, ".cache", "async-substrate-interface")
    assert loc.debug_log == os.path.join(home, ".bittensor", "debug.txt")
    assert loc.neuron_data == os.path.join(home, ".bittensor", "miners")
    assert loc.hf_hub_cache == os.path.join(home, ".cache", "huggingface", "hub")


def test_resolve_honours_tool_overrides(tmp_path):
    env = {
        "BITTENSOR_RUNTIME_CACHE_DIR": str(tmp_path / "rc"),
        "CACHE_LOCATION": str(tmp_path / "sub.db"),
        "BTCLI_DEBUG_FILE": str(tmp_path / "dbg.txt"),
        "HF_HUB_CACHE": str(tmp_path / "hub"),
    }
    loc = resolve(str(tmp_path / "home"), env=env)
    assert loc.runtime_cache == str(tmp_path / "rc")
    assert loc.substrate_cache == str(tmp_path / "sub.db")
    assert loc.debug_log == str(tmp_path / "dbg.txt")
    assert loc.hf_hub_cache == str(tmp_path / "hub")


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"HF_HOME": "/data/hf"}, os.path.join("/data/hf", "hub")),
        ({"XDG_CACHE_HOME": "/xdg"}, os.path.join("/xdg", "huggingface", "hub")),
        (
            {"HF_HOME": "/data/hf", "XDG_CACHE_HOME": "/xdg"},
            os.path.join("/data/hf", "hub"),
        ),
    ],
)
def test_hf_cache_precedence(tmp_path, env, expected):
    assert resolve(str(tmp_path), env=env).hf_hub_cache == os.path.abspath(expected)


def test_configured_wallet_paths_reads_json_and_yaml(tmp_path):
    home = tmp_path / "home"
    write(home / ".bittensor" / "btcli.json", '{"wallet_path": "~/keys/json"}')
    write(home / ".bittensor" / "config.yml", "network: finney\nwallet_path: '/srv/keys'  # x\n")
    loc = resolve(str(home), env={})
    paths = configured_wallet_paths(loc, env={})
    assert str(home / "keys" / "json") in paths
    assert os.path.abspath("/srv/keys") in paths


def test_configured_wallet_paths_ignores_null_and_garbage(tmp_path):
    home = tmp_path / "home"
    write(home / ".bittensor" / "btcli.json", "not json")
    write(home / ".bittensor" / "config.yml", "wallet_path: ~\n")
    write(home / ".bittensor" / "btcli.yaml", "wallet_path: null\n")
    assert configured_wallet_paths(resolve(str(home), env={}), env={}) == []


# --- detection ---------------------------------------------------------------


def test_discover_classifies_every_known_item(tmp_path):
    home = make_home(tmp_path)
    rules = _by_rule(discover(home=str(home)))

    assert rules["bt.runtime-cache"][0].action is Action.CLEAN
    assert rules["bt.substrate-cache"][0].action is Action.CLEAN
    assert rules["bt.substrate-cache"][0].is_file
    assert rules["bt.debug-log"][0].action is Action.CLEAN
    assert rules["bt.debug-export"][0].opt_in == "exports"
    assert rules["bt.dashboards"][0].opt_in == "exports"
    assert rules["bt.neuron-data"][0].action is Action.REPORT
    assert rules["bt.wallets"][0].action is Action.PROTECTED
    protected = {Path(f.path).name for f in rules["bt.user-data"]}
    assert protected == {"config.yml", "bittensor.db", "btcli_proxies.json"}
    assert [Path(f.path).name for f in rules["bt.unrecognized"]] == ["notes.txt"]
    models = {f.label for f in rules["bt.hf-model"]}
    assert models == {"Hugging Face model: org/model-a", "Hugging Face dataset: org/data-b"}


def test_wallets_are_never_sized(tmp_path):
    home = make_home(tmp_path)
    wallets = [f for f in discover(home=str(home)) if f.rule_id == "bt.wallets"]
    assert wallets and all(f.size == 0 for f in wallets)


def test_sizes_are_measured(tmp_path):
    home = make_home(tmp_path)
    rules = _by_rule(discover(home=str(home)))
    assert rules["bt.runtime-cache"][0].size == 8192
    assert rules["bt.substrate-cache"][0].size == 2048


def test_findings_are_ordered_by_action_then_size(tmp_path):
    home = make_home(tmp_path)
    findings = discover(home=str(home))
    order = [Action.CLEAN, Action.OPT_IN, Action.REPORT, Action.PROTECTED]
    ranks = [order.index(f.action) for f in findings]
    assert ranks == sorted(ranks)
    cleans = [f.size for f in findings if f.action is Action.CLEAN]
    assert cleans == sorted(cleans, reverse=True)


def test_empty_home_finds_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert discover(home=str(home)) == []


def test_substrate_cache_directory_is_report_only(tmp_path):
    home = tmp_path / "home"
    write(home / ".cache" / "async-substrate-interface" / "x", "unexpected")
    [finding] = discover(home=str(home))
    assert finding.rule_id == "bt.substrate-cache"
    assert finding.action is Action.REPORT


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symlinks")
def test_symlinked_cache_is_not_offered(tmp_path):
    home = tmp_path / "home"
    real = write(tmp_path / "elsewhere" / "f.bin", "x").parent
    (home / ".bittensor").mkdir(parents=True)
    try:
        os.symlink(real, home / ".bittensor" / "runtime-cache")
    except OSError:
        pytest.skip("symlinks not permitted")
    rules = _by_rule(discover(home=str(home)))
    assert "bt.runtime-cache" not in rules


def test_configured_wallet_path_is_protected(tmp_path):
    home = tmp_path / "home"
    custom = tmp_path / "vault"
    write(custom / "default" / "coldkey", "k")
    write(home / ".bittensor" / "btcli.json", f'{{"wallet_path": "{custom.as_posix()}"}}')
    wallets = [f for f in discover(home=str(home)) if f.rule_id == "bt.wallets"]
    assert [f.path for f in wallets] == [str(custom)]


def test_subtensor_target_is_found_under_root(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    projects = tmp_path / "projects"
    checkout = make_subtensor_checkout(projects / "chain")
    [finding] = discover(home=str(home), roots=[str(projects)])
    assert finding.rule_id == "bt.subtensor-target"
    assert finding.path == str(checkout / "target")
    assert finding.action is Action.OPT_IN and finding.opt_in == "builds"
    assert finding.size == 16384


def test_other_rust_projects_are_ignored(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    projects = tmp_path / "projects"
    write(projects / "other" / "Cargo.toml", '[package]\nname = "unrelated"\n')
    write(projects / "other" / "target" / "debug" / "bin", "b")
    assert discover(home=str(home), roots=[str(projects)]) == []


def test_select_for_clean_defaults_and_groups(tmp_path):
    home = make_home(tmp_path)
    projects = tmp_path / "projects"
    make_subtensor_checkout(projects)
    findings = discover(home=str(home), roots=[str(projects)])

    default = {f.rule_id for f in select_for_clean(findings)}
    assert default == {"bt.runtime-cache", "bt.substrate-cache", "bt.debug-log"}

    everything = {
        f.rule_id for f in select_for_clean(findings, ["exports", "model-caches", "builds"])
    }
    assert everything == default | {
        "bt.debug-export",
        "bt.dashboards",
        "bt.hf-model",
        "bt.subtensor-target",
    }
    assert "bt.neuron-data" not in everything
    assert "bt.wallets" not in everything


def test_select_for_clean_rejects_unknown_group(tmp_path):
    with pytest.raises(ValueError, match="wallets"):
        select_for_clean([], ["wallets"])
