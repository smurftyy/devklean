"""Devklean BT: the wallet and key-material guard."""

from __future__ import annotations

import os

import pytest

from bittensor_helpers import make_home, make_wallet, write
from devklean.ecosystems.bittensor import BittensorSafetyValidator, resolve


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path)


@pytest.fixture
def guard(home):
    return BittensorSafetyValidator(resolve(str(home), env={}), protected_paths=frozenset())


def _rule(guard, path):
    violation = guard.validate(str(path))
    return violation.rule if violation else None


def test_allows_regenerable_cache(guard, home):
    assert _rule(guard, home / ".bittensor" / "runtime-cache") is None
    assert _rule(guard, home / ".cache" / "async-substrate-interface") is None
    assert _rule(guard, home / ".bittensor" / "debug.txt") is None


def test_refuses_wallet_directory_and_contents(guard, home):
    wallets = home / ".bittensor" / "wallets"
    assert _rule(guard, wallets) == "wallet_directory"
    assert _rule(guard, wallets / "default") == "wallet_directory"
    assert _rule(guard, wallets / "default" / "hotkeys") == "wallet_directory"
    assert _rule(guard, wallets / "default" / "coldkey") == "wallet_directory"


def test_refuses_ancestors_of_wallets(guard, home):
    assert _rule(guard, home / ".bittensor") == "contains_wallets"
    assert _rule(guard, home.parent) == "contains_wallets"


def test_refuses_bittensor_home_even_before_a_wallet_exists(tmp_path):
    home = tmp_path / "h"
    (home / ".bittensor").mkdir(parents=True)
    guard = BittensorSafetyValidator(resolve(str(home), env={}), protected_paths=frozenset())
    assert _rule(guard, home / ".bittensor") == "contains_wallets"


@pytest.mark.parametrize(
    "name",
    [
        "config.yml",
        "btcli.yaml",
        "btcli.json",
        "bittensor.db",
        "btcli_proxies.json",
        "extension_bridge.token",
    ],
)
def test_refuses_user_data(guard, home, name):
    path = write(home / ".bittensor" / name, "data")
    assert _rule(guard, path) == "bittensor_user_data"


def test_refuses_cache_with_planted_key_file(guard, home):
    planted = home / ".bittensor" / "runtime-cache" / "nested" / "coldkey"
    write(planted, "secret")
    assert _rule(guard, home / ".bittensor" / "runtime-cache") == "contains_key_material"


def test_refuses_dir_holding_a_copied_wallet(guard, tmp_path):
    backup = tmp_path / "somewhere" / "cache"
    make_wallet(backup / "old")
    assert _rule(guard, backup) == "contains_key_material"


@pytest.mark.parametrize("name", ["coldkey", "coldkeypub.txt", "hotkeys", "evmkeys"])
def test_refuses_key_names_anywhere(guard, tmp_path, name):
    path = tmp_path / "anywhere" / name
    if name in {"hotkeys", "evmkeys"}:
        path.mkdir(parents=True)
    else:
        write(path, "k")
    assert _rule(guard, path) == "key_material"


def test_refuses_configured_wallet_path(home, tmp_path):
    custom = tmp_path / "vault"
    make_wallet(custom)
    guard = BittensorSafetyValidator(
        resolve(str(home), env={}), [str(custom)], protected_paths=frozenset()
    )
    assert _rule(guard, custom) == "wallet_directory"
    assert _rule(guard, tmp_path) == "contains_wallets"


def test_refuses_when_too_large_to_check(home):
    cache = home / ".bittensor" / "runtime-cache"
    for i in range(5):
        write(cache / f"f{i}", "x")
    guard = BittensorSafetyValidator(
        resolve(str(home), env={}), entry_budget=3, protected_paths=frozenset()
    )
    assert _rule(guard, cache) == "key_scan_incomplete"


def test_refuses_when_a_subdirectory_cannot_be_read(guard, home, monkeypatch):
    cache = home / ".bittensor" / "runtime-cache"
    locked = cache / "locked"
    locked.mkdir()
    real_scandir = os.scandir

    def scandir(path):
        if os.fspath(path) == str(locked):
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    violation = guard.validate(str(cache))
    assert violation is not None
    assert violation.rule == "key_scan_incomplete"
    assert "could not be read" in violation.message


def test_refuses_when_an_entry_type_cannot_be_read(guard, home, monkeypatch):
    cache = home / ".bittensor" / "runtime-cache"
    real_scandir = os.scandir

    class _Entry:
        def __init__(self, entry):
            self._entry = entry
            self.name = entry.name
            self.path = entry.path

        def is_dir(self, follow_symlinks=True):
            raise OSError(5, "Input/output error", self.path)

    class _Listing:
        def __init__(self, path):
            self._inner = real_scandir(path)

        def __enter__(self):
            return (_Entry(entry) for entry in self._inner.__enter__())

        def __exit__(self, *exc):
            return self._inner.__exit__(*exc)

    monkeypatch.setattr(os, "scandir", _Listing)
    violation = guard.validate(str(cache))
    assert violation is not None
    assert violation.rule == "key_scan_incomplete"


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symlinks")
def test_symlink_to_wallet_is_refused(guard, home, tmp_path):
    link = tmp_path / "innocent-cache"
    try:
        os.symlink(home / ".bittensor" / "wallets", link)
    except OSError:
        pytest.skip("symlinks not permitted")
    assert _rule(guard, link) is not None


def test_partition_keeps_wallets_out(guard, home):
    from devklean.models import CleanableItem

    items = [
        CleanableItem(str(home / ".bittensor" / "runtime-cache"), "runtime-cache", 1, "cache"),
        CleanableItem(str(home / ".bittensor" / "wallets"), "wallets", 1, "wallets"),
    ]
    safe, blocked = guard.partition(items)
    assert [i.name for i in safe] == ["runtime-cache"]
    assert [i.name for i, _ in blocked] == ["wallets"]
