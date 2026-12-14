"""Where the Bittensor toolchain keeps things on disk.

Every default and override below was read from the published source of the
package that owns it, not inferred:

- ``bittensor`` 11.3.11 (SDK + ``btcli``):
  ``bittensor/wallet.py`` (``~/.bittensor/wallets``; keyfiles ``coldkey``,
  ``coldkeypub.txt``, ``hotkeys/<name>``, ``hotkeys/<name>pub.txt``),
  ``bittensor/evm/keys.py`` (``wallets/<wallet>/evmkeys/<name>``),
  ``bittensor/config.py`` (``btcli.json`` and the ``btcli_*.json`` files,
  ``BTCLI_CONFIG``), ``bittensor/_transport/runtime.py`` (metadata cache in
  ``~/.bittensor/runtime-cache``, ``BITTENSOR_RUNTIME_CACHE_DIR``),
  ``bittensor/extension/tokens.py`` and ``session.py``
  (``extension_bridge.token`` / ``.pid``).
- ``bittensor-cli`` 9.23.2 (``btcli`` v9): ``bittensor_cli/src/__init__.py``
  (``config.yml``, ``debug.txt``, ``bittensor.db``, ``miners`` logging
  directory, ``dashboard``), ``bittensor_cli/cli.py`` (``BTCLI_CONFIG_PATH``,
  ``BTCLI_DEBUG_FILE``, ``BTCLI_PROXIES_PATH``, ``debug-export``,
  ``btcli.yaml``).
- ``async-substrate-interface`` 2.2.1 (used by btcli v9 and many neurons):
  ``utils/cache.py`` (SQLite cache *file* at
  ``~/.cache/async-substrate-interface``, ``CACHE_LOCATION``).
- ``huggingface_hub`` environment-variable reference: ``HF_HUB_CACHE``
  defaults to ``$HF_HOME/hub``; ``HF_HOME`` defaults to
  ``$XDG_CACHE_HOME/huggingface`` when ``XDG_CACHE_HOME`` is set, else
  ``~/.cache/huggingface``.

Nothing here touches the filesystem except :func:`configured_wallet_paths`,
which only *reads* the btcli config files to find a custom wallet location so
it can be protected.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Mapping

# Names that identify wallet key material wherever they appear.
KEY_FILE_NAMES = frozenset({"coldkey", "coldkeypub.txt"})
KEY_DIR_NAMES = frozenset({"hotkeys", "evmkeys"})

# Files and directories directly under ~/.bittensor that hold user data or
# configuration. Listed explicitly so they are reported as protected rather
# than as "unrecognized".
PROTECTED_BASE_ENTRIES = frozenset(
    {
        "wallets",
        "config.yml",  # btcli v9 config
        "btcli.yaml",  # btcli v9 config (newer name)
        "btcli.json",  # bittensor 11 btcli config
        "bittensor.db",  # btcli v9 address book, proxies, saved tables
        "extension_bridge.token",
        "extension_bridge.pid",
    }
)

# bittensor 11 keeps its address book, proxies, multisigs and protected
# accounts in btcli_*.json files. Some are caches, but they are small and
# mixed with user-entered data, so the whole family is protected.
PROTECTED_BASE_PREFIX = "btcli_"


@dataclass(frozen=True)
class Locations:
    """Resolved on-disk locations for one user."""

    home: str
    base: str  # ~/.bittensor
    wallets: str
    runtime_cache: str
    substrate_cache: str
    debug_log: str
    debug_export: str
    dashboards: str
    neuron_data: str
    hf_hub_cache: str


def _expand(path: str, home: str) -> str:
    if path == "~" or path.startswith("~/") or path.startswith("~" + os.sep):
        path = home + path[1:]
    return os.path.abspath(path)


def resolve(home: str | None = None, env: Mapping[str, str] | None = None) -> Locations:
    """Resolve every location, honouring the same overrides the tools honour."""
    env = os.environ if env is None else env
    home = os.path.abspath(home or os.path.expanduser("~"))
    base = os.path.join(home, ".bittensor")

    def pick(var: str, default: str) -> str:
        value = env.get(var)
        return _expand(value, home) if value else default

    hf_home = env.get("HF_HOME")
    if hf_home:
        hf_root = _expand(hf_home, home)
    elif env.get("XDG_CACHE_HOME"):
        hf_root = os.path.join(_expand(env["XDG_CACHE_HOME"], home), "huggingface")
    else:
        hf_root = os.path.join(home, ".cache", "huggingface")

    return Locations(
        home=home,
        base=base,
        wallets=os.path.join(base, "wallets"),
        runtime_cache=pick("BITTENSOR_RUNTIME_CACHE_DIR", os.path.join(base, "runtime-cache")),
        substrate_cache=pick(
            "CACHE_LOCATION", os.path.join(home, ".cache", "async-substrate-interface")
        ),
        debug_log=pick("BTCLI_DEBUG_FILE", os.path.join(base, "debug.txt")),
        debug_export=os.path.join(base, "debug-export"),
        dashboards=os.path.join(base, "dashboard"),
        neuron_data=os.path.join(base, "miners"),
        hf_hub_cache=pick("HF_HUB_CACHE", os.path.join(hf_root, "hub")),
    )


_YAML_WALLET_PATH = re.compile(r"^\s*wallet_path\s*:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$")


def configured_wallet_paths(
    locations: Locations, env: Mapping[str, str] | None = None
) -> list[str]:
    """Return wallet directories set in btcli configuration, if any.

    Reads ``wallet_path`` from bittensor 11's ``btcli.json`` (or
    ``BTCLI_CONFIG``) and btcli v9's ``config.yml`` / ``btcli.yaml`` (or
    ``BTCLI_CONFIG_PATH``). The YAML files are read with a single-key line
    match so devklean needs no YAML dependency; an unreadable or unexpected
    file simply contributes nothing. These paths are only ever *added* to the
    protected set.
    """
    env = os.environ if env is None else env
    found: list[str] = []

    json_path = env.get("BTCLI_CONFIG") or os.path.join(locations.base, "btcli.json")
    try:
        with open(_expand(json_path, locations.home), encoding="utf-8") as handle:
            data = json.load(handle)
        value = data.get("wallet_path") if isinstance(data, dict) else None
        if isinstance(value, str) and value.strip():
            found.append(_expand(value.strip(), locations.home))
    except (OSError, ValueError):
        pass

    yaml_candidates = [
        env.get("BTCLI_CONFIG_PATH") or os.path.join(locations.base, "config.yml"),
        os.path.join(locations.base, "btcli.yaml"),
    ]
    for candidate in yaml_candidates:
        try:
            with open(_expand(candidate, locations.home), encoding="utf-8") as handle:
                for line in handle:
                    match = _YAML_WALLET_PATH.match(line)
                    if match:
                        value = match.group(1).strip()
                        if value and value.lower() not in {"null", "none", "~"}:
                            found.append(_expand(value, locations.home))
        except OSError:
            pass

    unique: list[str] = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique
