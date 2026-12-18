"""Key-material guard for Devklean BT.

``BittensorSafetyValidator`` extends devklean's ``SafetyValidator`` (root,
home, mount point, protected system directory, symlink) with rules that keep
Bittensor wallets and configuration out of reach of any deletion, whatever the
rule table or a caller asks for. It is the last check before ``send2trash`` and
runs again at deletion time, so a wallet created after the scan is still
caught.

A path is refused when it:

1. is, or is inside, a wallet directory (the default ``~/.bittensor/wallets``
   and any ``wallet_path`` set in btcli configuration);
2. contains a wallet directory (which covers ``~/.bittensor`` itself and
   every directory above it);
3. is a protected entry directly under ``~/.bittensor`` (configuration,
   address book, bridge token);
4. is a key file (``coldkey``, ``coldkeypub.txt``) or a key directory
   (``hotkeys``, ``evmkeys``), or a directory that holds one anywhere below
   it;
5. is a directory too large to inspect within the entry budget, because
   "could not check" must never mean "safe";
6. is inside a local subtensor network's base path (``/tmp/one`` and so on)
   while a ``node-subtensor`` process is running, or while the process list
   cannot be read. This is checked again at deletion time, so a node started
   after the scan or after the confirmation prompt still blocks the delete.
"""

from __future__ import annotations

import os
from typing import Callable, Iterable

from devklean.deletion.safety import SafetyValidator, SafetyViolation
from devklean.ecosystems.bittensor import processes
from devklean.ecosystems.bittensor.locations import (
    KEY_DIR_NAMES,
    KEY_FILE_NAMES,
    PROTECTED_BASE_ENTRIES,
    PROTECTED_BASE_PREFIX,
    Locations,
)

# Upper bound on directory entries inspected when looking for key material
# below a candidate. Caches cleaned by Devklean BT are far below this; a
# directory that exceeds it is refused rather than trusted.
DEFAULT_ENTRY_BUDGET = 500_000


def _norm(path: str) -> str:
    normalized = os.path.normpath(os.path.realpath(path))
    return normalized.lower() if os.name == "nt" else normalized


def _is_key_name(name: str) -> bool:
    if os.name == "nt":
        # Windows file names are case-insensitive, so ``Coldkey`` is the same file.
        name = name.lower()
    return name in KEY_FILE_NAMES or name in KEY_DIR_NAMES


def _is_within(child: str, parent: str) -> bool:
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


class BittensorSafetyValidator(SafetyValidator):
    """``SafetyValidator`` plus wallet and key-material protection."""

    def __init__(
        self,
        locations: Locations,
        extra_wallet_paths: Iterable[str] = (),
        *,
        entry_budget: int = DEFAULT_ENTRY_BUDGET,
        allow_symlinks: bool = False,
        protected_paths: frozenset[str] | None = None,
        node_pids: Callable[[], set[int] | None] | None = None,
    ) -> None:
        super().__init__(allow_symlinks=allow_symlinks, protected_paths=protected_paths)
        self._base = _norm(locations.base)
        self._localnet = tuple(_norm(p) for p in locations.localnet_dirs)
        self._node_pids = node_pids
        wallets = [locations.wallets, *extra_wallet_paths]
        self._wallets = tuple(dict.fromkeys(_norm(p) for p in wallets))
        self._entry_budget = entry_budget

    def validate(self, path: str) -> SafetyViolation | None:
        violation = super().validate(path)
        if violation is not None:
            return violation

        real = _norm(path)

        for wallet in self._wallets:
            if _is_within(real, wallet):
                return self._refuse(path, "wallet_directory", "it is inside a wallet directory")
            if _is_within(wallet, real):
                return self._refuse(path, "contains_wallets", "it contains a wallet directory")

        if os.path.dirname(real) == self._base:
            name = os.path.basename(real)
            if name in PROTECTED_BASE_ENTRIES or name.startswith(PROTECTED_BASE_PREFIX):
                return self._refuse(
                    path, "bittensor_user_data", "it holds Bittensor configuration or user data"
                )

        if _is_key_name(os.path.basename(real)):
            return self._refuse(path, "key_material", "it is wallet key material")

        if any(_is_within(real, base) for base in self._localnet):
            pids = (self._node_pids or processes.running_node_pids)()
            if pids is None:
                return self._refuse(
                    path,
                    "localnet_node_unknown",
                    "devklean could not check whether a subtensor node is using it",
                )
            if pids:
                return self._refuse(
                    path, "localnet_node_running", "a node-subtensor process is running"
                )

        if os.path.isdir(path) and not os.path.islink(path):
            found = self._find_key_material(path)
            if found is _BUDGET_EXCEEDED:
                return self._refuse(
                    path,
                    "key_scan_incomplete",
                    "it is too large to check for wallet keys, so it is left alone",
                )
            if found is _UNREADABLE:
                return self._refuse(
                    path,
                    "key_scan_incomplete",
                    "part of it could not be read to check for wallet keys, so it is left alone",
                )
            if found is not None:
                return self._refuse(
                    path, "contains_key_material", f"it contains wallet key material ({found})"
                )

        return None

    def _find_key_material(self, path: str) -> object:
        """Return the first key file/dir below ``path``, None, or a sentinel.

        The sentinels are ``_BUDGET_EXCEEDED`` and ``_UNREADABLE``; both mean the
        subtree was not fully checked and the path must be refused.
        """
        seen = 0
        stack = [path]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        seen += 1
                        if seen > self._entry_budget:
                            return _BUDGET_EXCEEDED
                        if _is_key_name(entry.name):
                            return entry.path
                        try:
                            is_dir = entry.is_dir(follow_symlinks=False)
                        except OSError:
                            return _UNREADABLE
                        if is_dir:
                            stack.append(entry.path)
            except OSError:
                # An unreadable subtree may hold a key, so the check fails closed.
                return _UNREADABLE
        return None

    @staticmethod
    def _refuse(path: str, rule: str, why: str) -> SafetyViolation:
        return SafetyViolation(rule=rule, path=path, message=f"Refusing to delete '{path}': {why}.")


_BUDGET_EXCEEDED = object()
_UNREADABLE = object()
