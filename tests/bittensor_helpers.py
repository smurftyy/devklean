"""Builders for a fake Bittensor developer machine used by the Devklean BT tests."""

from __future__ import annotations

from pathlib import Path

ENV_VARS = (
    "BITTENSOR_RUNTIME_CACHE_DIR",
    "CACHE_LOCATION",
    "BTCLI_DEBUG_FILE",
    "BTCLI_CONFIG",
    "BTCLI_CONFIG_PATH",
    "HF_HOME",
    "HF_HUB_CACHE",
    "XDG_CACHE_HOME",
    "CARGO_TARGET_DIR",
    "PM2_HOME",
    "PM2_DEFAULT_LOG_PATH",
    "PM2_LOG_FILE_PATH",
)

COLDKEY_BYTES = b'{"crypto": "encrypted coldkey, must survive"}'


def write(path: Path, data: bytes | str = b"x" * 1024) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def make_wallet(wallets: Path, name: str = "default", hotkey: str = "default") -> Path:
    wallet = wallets / name
    write(wallet / "coldkey", COLDKEY_BYTES)
    write(wallet / "coldkeypub.txt", '{"ss58Address": "5F..."}')
    write(wallet / "hotkeys" / hotkey, '{"secretPhrase": "hotkey"}')
    write(wallet / "hotkeys" / f"{hotkey}pub.txt", '{"ss58Address": "5H..."}')
    return wallet


def make_home(tmp_path: Path) -> Path:
    """A home directory with every kind of Bittensor clutter devklean knows."""
    home = tmp_path / "home"
    base = home / ".bittensor"
    make_wallet(base / "wallets")
    write(base / "runtime-cache" / "md1-abcdef0123456789-312.bin", b"m" * 4096)
    write(base / "runtime-cache" / "md1-abcdef0123456789-313.bin", b"m" * 4096)
    write(home / ".cache" / "async-substrate-interface", b"s" * 2048)
    write(base / "debug.txt", "debug output")
    write(base / "debug-export", "exported debug output")
    write(base / "dashboard" / "default_123_abc.html", "<html></html>")
    write(base / "miners" / "default" / "default" / "netuid1" / "validator" / "state.npz", b"st")
    write(base / "config.yml", "wallet_name: default\nwallet_path: ~/.bittensor/wallets\n")
    write(base / "bittensor.db", b"sqlite")
    write(base / "btcli_proxies.json", "{}")
    write(base / "notes.txt", "my own notes")
    hub = home / ".cache" / "huggingface" / "hub"
    write(hub / "models--org--model-a" / "blobs" / "abc", b"w" * 8192)
    write(hub / "datasets--org--data-b" / "blobs" / "def", b"d" * 1024)
    write(hub / "version.txt", "1")
    return home


def make_subtensor_checkout(root: Path, name: str = "subtensor") -> Path:
    checkout = root / name
    write(checkout / "Cargo.toml", '[workspace]\nmembers = ["node", "runtime"]\n')
    write(checkout / "node" / "Cargo.toml", '[package]\nname = "node-subtensor"\n')
    write(checkout / "target" / "release" / "node-subtensor", b"b" * 16384)
    return checkout


def snapshot(path: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}
