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
- ``subtensor`` (RaoFoundation/subtensor, ``development`` at 17c6919):
  ``scripts/localnet.sh`` runs the local network's nodes with
  ``--base-path /tmp/one``, ``/tmp/two`` and ``/tmp/three``, records their
  PIDs in ``LOCALNET_PID_FILE`` (default ``/tmp/subtensor-localnet.pids``)
  and purges state with ``node-subtensor purge-chain``; every chain spec uses
  the id ``bittensor`` (``node/src/chain_spec/*.rs``).
- ``sc-cli`` 0.55.0 / ``sc-service`` 0.55.0 / ``directories`` 5.0.1: without
  ``--base-path`` a node uses ``ProjectDirs::from("", "", <executable>)``'s
  ``data_local_dir``, which for ``node-subtensor`` is
  ``$XDG_DATA_HOME/node-subtensor`` (``~/.local/share/node-subtensor``) on
  Linux, ``~/Library/Application Support/node-subtensor`` on macOS and
  ``%LOCALAPPDATA%\\node-subtensor\\data`` on Windows. Chain state lives in
  ``<base>/chains/<chain id>/``, and ``purge-chain`` removes its ``db``
  directory.
- ``pm2`` 7.1.4 (process manager many miners and validators run under):
  ``paths.js`` (``PM2_HOME``, default ``~/.pm2``; process logs in
  ``$PM2_HOME/logs``, ``PM2_DEFAULT_LOG_PATH``; daemon log
  ``$PM2_HOME/pm2.log``, ``PM2_LOG_FILE_PATH``) and ``lib/Common.js`` /
  ``lib/God.js`` (``<app>-out.log`` and ``<app>-error.log``, with ``-<pm_id>``
  before ``.log`` unless ``merge_logs`` is set).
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
import sys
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

# subtensor's chain specs all use this id, so chain state is under
# ``<base path>/chains/bittensor``.
SUBTENSOR_CHAIN_ID = "bittensor"
SUBTENSOR_EXECUTABLE = "node-subtensor"

# ``scripts/localnet.sh`` hard-codes these base paths under /tmp.
LOCALNET_NODE_DIRS = ("one", "two", "three")
LOCALNET_TMP_ROOT = "/tmp"
LOCALNET_PID_FILE_NAME = "subtensor-localnet.pids"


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
    node_base: str  # default --base-path of node-subtensor
    localnet_dirs: tuple[str, ...]  # localnet.sh --base-path directories ("" root: none)
    localnet_pid_file: str
    pm2_home: str  # PM2_HOME, default ~/.pm2
    pm2_logs: str  # process logs, $PM2_HOME/logs
    pm2_daemon_log: str  # pm2's own log, $PM2_HOME/pm2.log


def _expand(path: str, home: str) -> str:
    if path == "~" or path.startswith("~/") or path.startswith("~" + os.sep):
        path = home + path[1:]
    return os.path.abspath(path)


def default_node_base(home: str, env: Mapping[str, str], platform: str) -> str:
    """Return the base path ``node-subtensor`` uses when ``--base-path`` is not given."""
    if platform.startswith("win"):
        local = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return os.path.join(local, SUBTENSOR_EXECUTABLE, "data")
    if platform == "darwin":
        return os.path.join(home, "Library", "Application Support", SUBTENSOR_EXECUTABLE)
    data_home = env.get("XDG_DATA_HOME", "")
    # directories 5 ignores a relative XDG_DATA_HOME, as the XDG spec requires.
    if not os.path.isabs(data_home):
        data_home = os.path.join(home, ".local", "share")
    return os.path.join(data_home, SUBTENSOR_EXECUTABLE)


def resolve(
    home: str | None = None,
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
    tmp_root: str | None = None,
) -> Locations:
    """Resolve every location, honouring the same overrides the tools honour.

    ``platform`` defaults to ``sys.platform`` and ``tmp_root`` to ``/tmp``,
    the directory ``localnet.sh`` writes to. Both exist for tests. On Windows
    there is no localnet (the script is bash and writes to ``/tmp``), so
    ``localnet_dirs`` is empty.
    """
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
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

    pm2_home = pick("PM2_HOME", os.path.join(home, ".pm2"))

    tmp = LOCALNET_TMP_ROOT if tmp_root is None else os.path.abspath(tmp_root)
    if platform.startswith("win"):
        localnet_dirs: tuple[str, ...] = ()
    else:
        localnet_dirs = tuple(os.path.join(tmp, name) for name in LOCALNET_NODE_DIRS)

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
        node_base=default_node_base(home, env, platform),
        localnet_dirs=localnet_dirs,
        localnet_pid_file=env.get("LOCALNET_PID_FILE") or os.path.join(tmp, LOCALNET_PID_FILE_NAME),
        pm2_home=pm2_home,
        pm2_logs=pick("PM2_DEFAULT_LOG_PATH", os.path.join(pm2_home, "logs")),
        pm2_daemon_log=pick("PM2_LOG_FILE_PATH", os.path.join(pm2_home, "pm2.log")),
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
