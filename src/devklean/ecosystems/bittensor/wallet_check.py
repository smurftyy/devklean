"""Read-only safety checks on Bittensor wallets, for ``devklean-bt doctor``.

What is checked, and why:

- **Private key files** (``coldkey``, ``hotkeys/<name>``, ``evmkeys/<name>``)
  that other users can read or write. Both key writers create them owner-only
  (``0600``): ``bittensor`` 11.3.11 ``bittensor/keyfiles.py``
  (``Keyfile._stage_data`` calls ``os.fchmod(fd, 0o600)``) and ``btwallet``
  ``src/keyfile.rs`` (``_write_keyfile_data_to_file`` sets mode ``0o600``).
  Wider permissions usually come from copying, unpacking or syncing a wallet.
- **Public key files and wallet directories** that other users can *write*.
  Whoever can replace ``coldkeypub.txt`` can change the address shown for the
  wallet, and so where funds are sent.
- **An unencrypted coldkey.** Encrypted keyfiles start with ``$NACL``,
  ``$ANSIBLE_VAULT`` or ``gAAAAA`` (``btwallet`` ``src/keyfile.rs``,
  ``keyfile_data_is_encrypted``; ``bittensor`` 11 calls functions of the same
  names in ``bittensor-core``). Only those first bytes are read, and never
  shown. Hotkeys are unencrypted by design and are not flagged.
- **A wallet directory inside a Git work tree**, where a commit could publish
  the keys.
- **Free disk space** where ``node-subtensor`` keeps chain data, against the
  ~128 GB a lite node needs ("Running a node",
  https://www.bittensor.com/docs/guides/running-a-node). Information only.

Permission checks use POSIX mode bits and are skipped on Windows, where access
is governed by ACLs. Nothing here changes a file; fixes are printed as commands
for the user to run.

Results have three levels. ``warning`` is a problem found; ``incomplete``
means part of a wallet could not be assessed (a directory that cannot be
read, a key file that is a symbolic link, or more entries than the scan
limits), so "no warnings" must not be read as "safe"; ``info`` is context.
A wallets directory that is itself a symbolic link is followed, since moving
wallets to another disk and linking them back is common; links inside a
wallet are not followed.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
from dataclasses import asdict, dataclass
from typing import Mapping

from devklean.ecosystems.bittensor.locations import (
    Locations,
    configured_wallet_paths,
    resolve,
)

WARNING = "warning"
INCOMPLETE = "incomplete"
INFO = "info"

ENCRYPTED_PREFIXES = (b"$NACL", b"$ANSIBLE_VAULT", b"gAAAAA")
_PREFIX_BYTES = max(len(p) for p in ENCRYPTED_PREFIXES)

LITE_NODE_BYTES = 128 * 1000**3  # "~128 GB of disk" for a lite node

# Upper bounds so a huge or hostile directory cannot stall the check.
MAX_WALLETS = 500
MAX_KEYS_PER_DIR = 500


@dataclass(frozen=True)
class Issue:
    """One result of ``devklean-bt doctor``."""

    level: str  # "warning", "incomplete" or "info"
    code: str
    path: str
    message: str
    fix: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _lstat(path: str) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except OSError:
        return None


def _mode(st: os.stat_result) -> str:
    return format(stat.S_IMODE(st.st_mode), "04o")


def _is_encrypted(path: str) -> bool | None:
    """True or False from the file's first bytes; None if it cannot be read."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(_PREFIX_BYTES)
    except OSError:
        return None
    return head.startswith(ENCRYPTED_PREFIXES)


def _inside_git_work_tree(path: str) -> str:
    """Return the work tree root that contains ``path``, or ""."""
    current = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(current, ".git")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return ""
        current = parent


def _private_key_issues(path: str, label: str, posix: bool) -> list[Issue]:
    st = _lstat(path)
    if st is None or not stat.S_ISREG(st.st_mode) or not posix:
        return []
    if st.st_mode & 0o077:
        return [
            Issue(
                WARNING,
                "key_file_permissions",
                path,
                f"{label} can be read or changed by other users (mode {_mode(st)}); "
                "btcli creates key files as 0600.",
                f"chmod 600 '{path}'",
            )
        ]
    return []


def _not_writable_by_others(path: str, label: str, posix: bool) -> list[Issue]:
    st = _lstat(path)
    if st is None or not posix:
        return []
    if st.st_mode & 0o022:
        is_dir = stat.S_ISDIR(st.st_mode)
        return [
            Issue(
                WARNING,
                "writable_by_others",
                path,
                f"{label} can be changed by other users (mode {_mode(st)}), so they "
                "could replace a key or the address shown for the wallet.",
                f"chmod {'700' if is_dir else '600'} '{path}'",
            )
        ]
    return []


def _unreadable(path: str, what: str) -> Issue:
    return Issue(
        INCOMPLETE,
        "unreadable",
        path,
        f"{what} could not be read, so it was not checked.",
        "Run the check as the user that owns the wallet, or fix the directory's permissions.",
    )


def _listing(directory: str, limit: int, what: str) -> tuple[list[str], list[Issue]]:
    """Sorted names in ``directory`` (dot-files skipped), capped at ``limit``.

    Returns the issues that make the result incomplete: an unreadable
    directory, or more entries than ``limit``.
    """
    try:
        names = sorted(n for n in os.listdir(directory) if not n.startswith("."))
    except OSError:
        return [], [_unreadable(directory, what)]
    if len(names) <= limit:
        return names, []
    return names[:limit], [
        Issue(
            INCOMPLETE,
            "too_many_entries",
            directory,
            f"{what} has {len(names)} entries; only the first {limit} were checked.",
        )
    ]


def _symlink_skipped(path: str, label: str) -> Issue:
    return Issue(
        INCOMPLETE,
        "symlink_not_followed",
        path,
        f"{label} is a symbolic link; links inside a wallet are not followed, so the file "
        "it points to was not checked.",
        f"Check the target of '{path}' yourself, or replace the link with the file.",
    )


def _wallet_issues(wallet: str, posix: bool) -> list[Issue]:
    name = os.path.basename(wallet)
    issues = _not_writable_by_others(wallet, f"Wallet directory '{name}'", posix)

    coldkey = os.path.join(wallet, "coldkey")
    issues += _private_key_issues(coldkey, f"Coldkey of wallet '{name}'", posix)
    st = _lstat(coldkey)
    encrypted = _is_encrypted(coldkey) if st is not None and stat.S_ISREG(st.st_mode) else True
    if st is not None and stat.S_ISLNK(st.st_mode):
        issues.append(_symlink_skipped(coldkey, f"Coldkey of wallet '{name}'"))
    elif encrypted is None:
        issues.append(_unreadable(coldkey, f"Coldkey of wallet '{name}'"))
    elif encrypted is False:
        issues.append(
            Issue(
                WARNING,
                "coldkey_unencrypted",
                coldkey,
                f"Coldkey of wallet '{name}' is not encrypted, so anyone who gets the "
                "file controls the wallet's funds.",
                f"Re-create it from its mnemonic with a password: run `btcli wallet "
                f"regen-coldkey` for wallet '{name}' and set a password when asked.",
            )
        )
    issues += _not_writable_by_others(
        os.path.join(wallet, "coldkeypub.txt"), f"coldkeypub.txt of wallet '{name}'", posix
    )

    for sub in ("hotkeys", "evmkeys"):
        directory = os.path.join(wallet, sub)
        dst = _lstat(directory)
        if dst is None or not stat.S_ISDIR(dst.st_mode):
            continue
        issues += _not_writable_by_others(directory, f"{sub}/ of wallet '{name}'", posix)
        entries, partial = _listing(directory, MAX_KEYS_PER_DIR, f"{sub}/ of wallet '{name}'")
        issues += partial
        for entry in entries:
            path = os.path.join(directory, entry)
            label = f"{sub}/{entry} of wallet '{name}'"
            est = _lstat(path)
            if est is not None and stat.S_ISLNK(est.st_mode):
                if not entry.endswith("pub.txt"):
                    issues.append(_symlink_skipped(path, label))
                continue
            if entry.endswith("pub.txt"):
                issues += _not_writable_by_others(path, label, posix)
            else:
                issues += _private_key_issues(path, label, posix)
    return issues


def _wallet_dirs(root: str) -> tuple[list[str], list[Issue]]:
    """Wallet directories under ``root`` and the issues that limit the check.

    ``root`` itself may be a symbolic link (it is followed); a wallet entry
    that is a link is reported, not followed.
    """
    try:
        st = os.stat(root)
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [_unreadable(root, "The wallets directory")]
    if not stat.S_ISDIR(st.st_mode):
        return [], []
    names, issues = _listing(root, MAX_WALLETS, "The wallets directory")
    found = []
    for name in names:
        path = os.path.join(root, name)
        wst = _lstat(path)
        if wst is None:
            issues.append(_unreadable(path, f"Wallet '{name}'"))
        elif stat.S_ISLNK(wst.st_mode):
            issues.append(_symlink_skipped(path, f"Wallet '{name}'"))
        elif stat.S_ISDIR(wst.st_mode):
            found.append(path)
    return found, issues


def _disk_issue(node_base: str) -> list[Issue]:
    probe = node_base
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return []
        probe = parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError:
        return []
    gb = free / 1000**3
    if free >= LITE_NODE_BYTES:
        message = (
            f"{gb:.0f} GB free where node-subtensor keeps chain data; a lite node needs ~128 GB."
        )
    else:
        message = (
            f"Only {gb:.0f} GB free where node-subtensor keeps chain data; a lite node "
            "needs ~128 GB, so a local node would run out of space."
        )
    return [Issue(INFO, "disk_space", probe, message)]


def check(
    home: str | None = None,
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
) -> list[Issue]:
    """Run every check and return the issues, warnings first."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    posix = not platform.startswith("win")
    loc: Locations = resolve(home, env, platform=platform)

    roots: list[str] = []
    for root in [loc.wallets, *configured_wallet_paths(loc, env)]:
        if root not in roots:
            roots.append(root)

    issues: list[Issue] = []
    for root in roots:
        wallets, partial = _wallet_dirs(root)
        issues += partial
        if not wallets:
            continue
        if os.path.islink(root):
            issues.append(
                Issue(
                    INFO,
                    "wallets_symlinked",
                    root,
                    f"The wallets directory is a symbolic link to {os.path.realpath(root)}; "
                    "the wallets there were checked.",
                )
            )
        repo = _inside_git_work_tree(os.path.realpath(root))
        if repo:
            issues.append(
                Issue(
                    WARNING,
                    "wallet_in_git_repo",
                    root,
                    f"Wallets are inside the Git work tree at {repo}; a commit or push "
                    "could publish the keys.",
                    "Move the wallets out of the repository, or add the directory to "
                    ".gitignore and check `git log` for committed keys.",
                )
            )
        for wallet in wallets:
            try:
                issues += _wallet_issues(wallet, posix)
            except OSError:
                issues.append(_unreadable(wallet, f"Wallet '{os.path.basename(wallet)}'"))

    if not posix:
        issues.append(
            Issue(
                INFO,
                "permissions_not_checked",
                loc.wallets,
                "Key file permissions were not checked: Windows uses access control "
                "lists, not the mode bits this check reads.",
            )
        )
    issues += _disk_issue(loc.node_base)
    rank = {WARNING: 0, INCOMPLETE: 1, INFO: 2}
    issues.sort(key=lambda i: (rank.get(i.level, 3), i.path, i.code))
    return issues
