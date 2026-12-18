"""Devklean BT: ``devklean-bt doctor`` wallet safety checks (read-only)."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from bittensor_helpers import COLDKEY_BYTES, ENV_VARS, make_wallet, write
from devklean.ecosystems.bittensor import wallet_check
from devklean.ecosystems.bittensor.cli import run
from devklean.ecosystems.bittensor.wallet_check import WARNING, check

posix_only = pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX mode bits")

ENCRYPTED = b"$NACL" + b"\x00" * 64


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(wallet_check, "_disk_issue", lambda node_base: [])
    return home


def safe_wallet(home: Path, name: str = "default") -> Path:
    wallet = make_wallet(home / ".bittensor" / "wallets", name)
    (wallet / "coldkey").write_bytes(ENCRYPTED)
    if not sys.platform.startswith("win"):
        for path in [wallet, wallet / "hotkeys"]:
            os.chmod(path, 0o700)
        for path in [wallet / "coldkey", wallet / "hotkeys" / "default"]:
            os.chmod(path, 0o600)
        for path in [wallet / "coldkeypub.txt", wallet / "hotkeys" / "defaultpub.txt"]:
            os.chmod(path, 0o644)
    return wallet


def codes(issues) -> set[tuple[str, str]]:
    return {(i.code, os.path.basename(i.path)) for i in issues if i.level == WARNING}


def test_safe_wallet_has_no_warnings(home: Path) -> None:
    safe_wallet(home)
    assert codes(check(str(home), {})) == set()


def test_no_wallets_no_warnings(home: Path) -> None:
    assert codes(check(str(home), {})) == set()


def test_unencrypted_coldkey_is_flagged(home: Path) -> None:
    wallet = safe_wallet(home)
    (wallet / "coldkey").write_bytes(COLDKEY_BYTES)
    issues = check(str(home), {})
    assert ("coldkey_unencrypted", "coldkey") in codes(issues)
    # The key's contents never appear in the report.
    assert all(COLDKEY_BYTES.decode() not in i.message + i.fix for i in issues)


@pytest.mark.parametrize("prefix", [b"$NACL", b"$ANSIBLE_VAULT;1.1;AES256", b"gAAAAAB"])
def test_every_encrypted_format_is_accepted(home: Path, prefix: bytes) -> None:
    wallet = safe_wallet(home)
    (wallet / "coldkey").write_bytes(prefix + b"rest")
    assert "coldkey_unencrypted" not in {c for c, _ in codes(check(str(home), {}))}


def test_hotkeys_are_not_flagged_for_being_unencrypted(home: Path) -> None:
    safe_wallet(home)  # make_wallet writes a plaintext hotkey
    assert codes(check(str(home), {})) == set()


@posix_only
def test_readable_private_keys_are_flagged(home: Path) -> None:
    wallet = safe_wallet(home)
    os.chmod(wallet / "coldkey", 0o644)
    os.chmod(wallet / "hotkeys" / "default", 0o640)
    issues = check(str(home), {})
    assert codes(issues) == {
        ("key_file_permissions", "coldkey"),
        ("key_file_permissions", "default"),
    }
    fix = next(i.fix for i in issues if os.path.basename(i.path) == "coldkey")
    assert fix == f"chmod 600 '{wallet / 'coldkey'}'"


@posix_only
def test_public_files_may_be_readable_but_not_writable(home: Path) -> None:
    wallet = safe_wallet(home)
    assert codes(check(str(home), {})) == set()
    os.chmod(wallet / "coldkeypub.txt", 0o666)
    os.chmod(wallet, 0o777)
    assert codes(check(str(home), {})) == {
        ("writable_by_others", "coldkeypub.txt"),
        ("writable_by_others", "default"),
    }


@posix_only
def test_evm_keys_are_checked(home: Path) -> None:
    wallet = safe_wallet(home)
    key = write(wallet / "evmkeys" / "main", '{"crypto": {}}')
    os.chmod(wallet / "evmkeys", 0o700)
    os.chmod(key, 0o604)
    assert codes(check(str(home), {})) == {("key_file_permissions", "main")}


@posix_only
def test_symlinked_key_is_not_followed(home: Path, tmp_path: Path) -> None:
    wallet = safe_wallet(home)
    outside = write(tmp_path / "elsewhere", b"plain")
    os.chmod(outside, 0o644)
    (wallet / "coldkey").unlink()
    os.symlink(outside, wallet / "coldkey")
    assert codes(check(str(home), {})) == set()


def test_wallets_inside_a_git_repo_are_flagged(home: Path) -> None:
    safe_wallet(home)
    (home / ".git").mkdir()
    assert ("wallet_in_git_repo", "wallets") in codes(check(str(home), {}))


def test_configured_wallet_path_is_checked(home: Path, tmp_path: Path) -> None:
    custom = tmp_path / "custom-wallets"
    wallet = make_wallet(custom, "team")
    write(home / ".bittensor" / "btcli.json", json.dumps({"wallet_path": str(custom)}))
    issues = check(str(home), {})
    assert any(i.path == str(wallet / "coldkey") for i in issues)


def test_windows_skips_permission_checks(home: Path) -> None:
    wallet = safe_wallet(home)
    if not sys.platform.startswith("win"):
        os.chmod(wallet / "coldkey", 0o644)
    issues = check(str(home), {}, platform="win32")
    assert codes(issues) == set()
    assert any(i.code == "permissions_not_checked" for i in issues)


def test_disk_space_is_information(tmp_path: Path) -> None:
    issues = wallet_check._disk_issue(str(tmp_path / "missing" / "node-subtensor"))
    assert len(issues) == 1
    assert issues[0].level == "info"
    assert issues[0].path == str(tmp_path)


def test_doctor_text_and_exit_code(home: Path) -> None:
    out = io.StringIO()
    assert run(["doctor"], home=str(home), out=out) == 0
    assert "No wallet problems found." in out.getvalue()

    wallet = safe_wallet(home)
    (wallet / "coldkey").write_bytes(COLDKEY_BYTES)
    out = io.StringIO()
    assert run(["doctor"], home=str(home), out=out) == 1
    text = out.getvalue()
    assert "not encrypted" in text
    assert "devklean changed nothing" in text
    assert (wallet / "coldkey").read_bytes() == COLDKEY_BYTES


def test_doctor_json(home: Path) -> None:
    wallet = safe_wallet(home)
    (wallet / "coldkey").write_bytes(COLDKEY_BYTES)
    out = io.StringIO()
    assert run(["doctor", "--json"], home=str(home), out=out) == 1
    payload = json.loads(out.getvalue())
    assert payload["schema"] == "devklean-bt-doctor/1"
    assert payload["warnings"] == 1
    issue = payload["issues"][0]
    assert set(issue) == {"level", "code", "path", "message", "fix"}
    assert issue["code"] == "coldkey_unencrypted"
