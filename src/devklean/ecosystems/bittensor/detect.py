"""Devklean BT detection rules.

Each rule below is fixed data: a location (from :mod:`.locations`), an
:class:`~devklean.ecosystems.base.Action`, a risk tier, and the reason shown
to the user. Detection only reads the filesystem (``lstat``/``scandir``); it
never opens a wallet file and never modifies anything.

Rule table
----------

==============================  =========  ======  ==============================
rule_id                         action     risk    what
==============================  =========  ======  ==============================
bt.runtime-cache                clean      low     SDK 11 chain-metadata cache
bt.substrate-cache              clean      low     async-substrate-interface cache
bt.debug-log                    clean      low     btcli v9 debug log
bt.debug-export                 opt_in     low     debug log you exported
bt.dashboards                   opt_in     low     saved ``btcli view`` dashboards
bt.neuron-data                  report     high    miner/validator logs and state
bt.wallets / bt.user-data       protected  high    keys, config, address book
bt.unrecognized                 report     high    anything else in ~/.bittensor
bt.hf-model                     opt_in     medium  Hugging Face hub cache entries
bt.subtensor-target             opt_in     medium  subtensor checkout ``target/``
bt.localnet-state               opt_in     medium  localnet.sh chain database
bt.node-chain-data              report     high    node-subtensor default base path
bt.pm2-rotated-log              opt_in     low     log archive made by pm2-logrotate
                                                   or logrotate
bt.pm2-log                      report     medium  live pm2 process or daemon log
==============================  =========  ======  ==============================

``opt_in`` groups: ``exports`` (debug export, dashboards), ``model-caches``
(Hugging Face hub entries), ``builds`` (subtensor ``target/``) and
``localnet`` (local network chain databases) and ``pm2-logs`` (rotated pm2
log archives).

``bt.localnet-state`` is downgraded to ``report`` whenever a
``node-subtensor`` process is running or the process list cannot be read.
"""

from __future__ import annotations

import os
import re
from typing import Callable, Iterable, Mapping

from devklean.ecosystems.base import Action, Finding, path_size
from devklean.ecosystems.bittensor import processes
from devklean.ecosystems.bittensor.locations import (
    PROTECTED_BASE_ENTRIES,
    PROTECTED_BASE_PREFIX,
    SUBTENSOR_CHAIN_ID,
    Locations,
    configured_wallet_paths,
    resolve,
)
from devklean.signatures.registry import RiskLevel

OPT_IN_GROUPS = ("exports", "model-caches", "builds", "localnet", "pm2-logs")

# Archives of a pm2 log. pm2-logrotate 3.0.1 renames ``<name>.log`` to
# ``<name>__<date>.log`` (``.gz`` with ``compress``; the default date format
# starts with the year); the logrotate config that
# ``pm2 logrotate`` writes uses logrotate's numbered names (``.log.1``,
# ``.log.2.gz``), and logrotate's ``dateext`` appends ``-YYYYMMDD[HH]``.
_PM2_ROTATED = re.compile(r"(__\d.*\.log|\.log\.\d+|\.log-\d{8}(\d{2})?)(\.gz)?$")
# pm2-logrotate also rotates pm2.log and agent.log in PM2_HOME itself.
_PM2_HOME_LOGS = ("pm2", "agent")
# pm2 names process logs <app>-out.log / <app>-error.log, with -<pm_id> before
# .log unless merge_logs is set.
_PM2_APP_LOG = re.compile(r"^(?P<app>.+)-(out|error)(-\d+)?\.log$")
# Upper bound on directory entries read per pm2 directory.
MAX_PM2_ENTRIES = 5000

# Directories never descended into while looking for subtensor checkouts.
_PRUNE_DIRS = frozenset(
    {".git", "node_modules", "target", ".venv", "venv", "__pycache__", ".cache", ".tox"}
)

# A checkout is recognised as subtensor when one of these Cargo manifests
# names the node crate.
_SUBTENSOR_MANIFESTS = ("Cargo.toml", os.path.join("node", "Cargo.toml"))
_SUBTENSOR_MARKER = "node-subtensor"


def _exists(path: str) -> bool:
    return os.path.lexists(path)


def _finding(
    rule_id: str,
    path: str,
    *,
    label: str,
    kind: str,
    action: Action,
    risk: RiskLevel,
    reason: str,
    regenerate: str,
    opt_in: str = "",
) -> Finding:
    size, modified = path_size(path)
    return Finding(
        rule_id=rule_id,
        path=path,
        label=label,
        kind=kind,
        action=action,
        risk=risk,
        size=size,
        reason=reason,
        regenerate=regenerate,
        opt_in=opt_in,
        is_file=os.path.isfile(path) and not os.path.islink(path),
        modified=modified,
    )


def _home_findings(loc: Locations, wallet_paths: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    claimed: set[str] = set()

    def add(finding: Finding) -> None:
        findings.append(finding)
        claimed.add(os.path.normpath(finding.path))

    if os.path.isdir(loc.runtime_cache) and not os.path.islink(loc.runtime_cache):
        add(
            _finding(
                "bt.runtime-cache",
                loc.runtime_cache,
                label="Bittensor SDK metadata cache",
                kind="cache",
                action=Action.CLEAN,
                risk=RiskLevel.LOW,
                reason="Chain runtime metadata cached by the bittensor SDK, one file per "
                "runtime version. Old versions are never read again.",
                regenerate="Fetched again from the chain on the next connection.",
            )
        )

    if _exists(loc.substrate_cache) and not os.path.islink(loc.substrate_cache):
        if os.path.isfile(loc.substrate_cache):
            add(
                _finding(
                    "bt.substrate-cache",
                    loc.substrate_cache,
                    label="async-substrate-interface cache",
                    kind="cache",
                    action=Action.CLEAN,
                    risk=RiskLevel.LOW,
                    reason="SQLite cache of chain queries written by async-substrate-interface "
                    "(used by btcli v9 and many neurons).",
                    regenerate="Recreated on the next cached chain query.",
                )
            )
        else:
            add(
                _finding(
                    "bt.substrate-cache",
                    loc.substrate_cache,
                    label="async-substrate-interface cache (unexpected layout)",
                    kind="cache",
                    action=Action.REPORT,
                    risk=RiskLevel.MEDIUM,
                    reason="Expected a single cache file here but found a directory, so "
                    "devklean leaves it alone.",
                    regenerate="Unknown.",
                )
            )

    if os.path.isfile(loc.debug_log) and not os.path.islink(loc.debug_log):
        add(
            _finding(
                "bt.debug-log",
                loc.debug_log,
                label="btcli debug log",
                kind="log",
                action=Action.CLEAN,
                risk=RiskLevel.LOW,
                reason="Debug output of the last btcli v9 command; overwritten on every run.",
                regenerate="Written again by the next btcli command.",
            )
        )

    if os.path.isfile(loc.debug_export) and not os.path.islink(loc.debug_export):
        add(
            _finding(
                "bt.debug-export",
                loc.debug_export,
                label="btcli debug export",
                kind="export",
                action=Action.OPT_IN,
                risk=RiskLevel.LOW,
                reason="A debug log you saved with `btcli --debug`, usually for a bug report.",
                regenerate="Not regenerable; export a new one with `btcli --debug`.",
                opt_in="exports",
            )
        )

    if os.path.isdir(loc.dashboards) and not os.path.islink(loc.dashboards):
        add(
            _finding(
                "bt.dashboards",
                loc.dashboards,
                label="Saved btcli dashboards",
                kind="export",
                action=Action.OPT_IN,
                risk=RiskLevel.LOW,
                reason="HTML snapshots saved by `btcli view dashboard`. A fresh one shows "
                "current data; these old snapshots cannot be rebuilt.",
                regenerate="`btcli view dashboard` makes a new snapshot.",
                opt_in="exports",
            )
        )

    if os.path.isdir(loc.neuron_data) and not os.path.islink(loc.neuron_data):
        add(
            _finding(
                "bt.neuron-data",
                loc.neuron_data,
                label="Miner and validator data",
                kind="neuron-data",
                action=Action.REPORT,
                risk=RiskLevel.HIGH,
                reason="Default logging directory for subnet neurons. Subnets also keep "
                "validator state here (scores, checkpoints) that cannot be regenerated, "
                "so devklean only reports its size.",
                regenerate="Not regenerable in general; check your subnet's docs.",
            )
        )

    for wallet in [loc.wallets, *wallet_paths]:
        if _exists(wallet):
            findings.append(
                Finding(
                    rule_id="bt.wallets",
                    path=wallet,
                    label="Wallets (keys)",
                    kind="wallet",
                    action=Action.PROTECTED,
                    risk=RiskLevel.HIGH,
                    size=0,
                    reason="Coldkeys and hotkeys. Never touched; not even sized.",
                    regenerate="Only from your mnemonic.",
                )
            )
            claimed.add(os.path.normpath(wallet))

    if os.path.isdir(loc.base) and not os.path.islink(loc.base):
        try:
            names = sorted(os.listdir(loc.base))
        except OSError:
            names = []
        for name in names:
            path = os.path.join(loc.base, name)
            if os.path.normpath(path) in claimed:
                continue
            if name in PROTECTED_BASE_ENTRIES or name.startswith(PROTECTED_BASE_PREFIX):
                findings.append(
                    Finding(
                        rule_id="bt.user-data",
                        path=path,
                        label="Bittensor configuration and user data",
                        kind="user-data",
                        action=Action.PROTECTED,
                        risk=RiskLevel.HIGH,
                        size=0,
                        reason="Configuration, address book, proxies or bridge token.",
                        regenerate="Not regenerable.",
                    )
                )
                continue
            findings.append(
                _finding(
                    "bt.unrecognized",
                    path,
                    label="Unrecognized Bittensor file",
                    kind="unknown",
                    action=Action.REPORT,
                    risk=RiskLevel.HIGH,
                    reason="Not in devklean's rule table, so it is left alone.",
                    regenerate="Unknown.",
                )
            )

    return findings


def _hf_findings(loc: Locations) -> list[Finding]:
    hub = loc.hf_hub_cache
    if not os.path.isdir(hub) or os.path.islink(hub):
        return []
    findings: list[Finding] = []
    try:
        names = sorted(os.listdir(hub))
    except OSError:
        return []
    for name in names:
        kind_prefix = name.split("--", 1)[0]
        if kind_prefix not in {"models", "datasets", "spaces"} or "--" not in name:
            continue
        path = os.path.join(hub, name)
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        repo = name.split("--", 1)[1].replace("--", "/")
        findings.append(
            _finding(
                "bt.hf-model",
                path,
                label=f"Hugging Face {kind_prefix[:-1]}: {repo}",
                kind="model-cache",
                action=Action.OPT_IN,
                risk=RiskLevel.MEDIUM,
                reason="Downloaded by miners/validators (and any other Hugging Face tool on "
                "this machine). Large, and slow to download again.",
                regenerate="Downloaded again on next use (needs network, may need a token).",
                opt_in="model-caches",
            )
        )
    return findings


def _real_dir(path: str) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)


def _localnet_findings(loc: Locations, node_pids: set[int] | None) -> list[Finding]:
    """Chain databases left by ``scripts/localnet.sh``.

    Only ``<base>/chains/bittensor/db`` is offered, which is exactly what
    ``node-subtensor purge-chain`` (and so ``localnet.sh``) removes. Node keys
    and the rest of the base path are left in place.
    """
    findings: list[Finding] = []
    for base in loc.localnet_dirs:
        db = os.path.join(base, "chains", SUBTENSOR_CHAIN_ID, "db")
        if not (_real_dir(base) and _real_dir(os.path.dirname(db)) and _real_dir(db)):
            continue
        name = os.path.basename(base)
        if node_pids is None:
            action, reason = (
                Action.REPORT,
                "Chain database of a local subtensor network. devklean could not "
                "read the process list to check that no node is using it, so it is "
                "left alone.",
            )
        elif node_pids:
            action, reason = (
                Action.REPORT,
                "Chain database of a local subtensor network. A node-subtensor "
                "process is running and may have it open, so it is left alone. "
                "Stop the node and scan again.",
            )
        else:
            action, reason = (
                Action.OPT_IN,
                "Chain database of a local subtensor network started by "
                "`scripts/localnet.sh`. No node-subtensor process is running. "
                "This is what `node-subtensor purge-chain` removes; node keys are kept.",
            )
        findings.append(
            _finding(
                "bt.localnet-state",
                db,
                label=f"subtensor localnet chain data ({name})",
                kind="chain-data",
                action=action,
                risk=RiskLevel.MEDIUM,
                reason=reason,
                regenerate="A fresh chain is created by the next `scripts/localnet.sh` "
                "run (it purges this by default unless `--no-purge` is given).",
                opt_in="localnet" if action is Action.OPT_IN else "",
            )
        )
    return findings


def _node_base_findings(loc: Locations) -> list[Finding]:
    """A node's synced chain at the default ``--base-path``. Reported only."""
    base = loc.node_base
    if not _real_dir(os.path.join(base, "chains")):
        return []
    return [
        _finding(
            "bt.node-chain-data",
            base,
            label="subtensor node chain data",
            kind="chain-data",
            action=Action.REPORT,
            risk=RiskLevel.HIGH,
            reason="Default data directory of node-subtensor when it runs without "
            "`--base-path`. It can hold a synced mainnet or testnet chain, which takes "
            "a long time to sync again, so devklean only reports its size.",
            regenerate="Synced again from the network; `node-subtensor purge-chain` "
            "removes it deliberately.",
        )
    ]


def _pm2_entries(directory: str) -> list[os.DirEntry[str]]:
    if not _real_dir(directory):
        return []
    entries: list[os.DirEntry[str]] = []
    try:
        with os.scandir(directory) as it:
            for entry in it:
                if len(entries) >= MAX_PM2_ENTRIES:
                    break
                try:
                    if entry.is_file(follow_symlinks=False):
                        entries.append(entry)
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(entries, key=lambda e: e.name)


def _pm2_rotated(path: str) -> Finding:
    return _finding(
        "bt.pm2-rotated-log",
        path,
        label="pm2 rotated log",
        kind="log",
        action=Action.OPT_IN,
        risk=RiskLevel.LOW,
        reason="An archive of a pm2 log made by pm2-logrotate or logrotate. pm2 no longer "
        "writes to it.",
        regenerate="Not regenerated: it is old log output. The live log keeps recording.",
        opt_in="pm2-logs",
    )


def _pm2_findings(loc: Locations) -> list[Finding]:
    """Rotated pm2 log archives (opt-in) and live pm2 logs (report only).

    A live log is held open by pm2, so moving it to the trash would not free
    its space; the finding names ``pm2 flush``, which empties it in place.
    """
    findings: list[Finding] = []
    seen: set[str] = set()

    def add(finding: Finding) -> None:
        seen.add(os.path.normpath(finding.path))
        findings.append(finding)

    for entry in _pm2_entries(loc.pm2_logs):
        path = os.path.normpath(entry.path)
        if path == os.path.normpath(loc.pm2_daemon_log):
            continue
        if _PM2_ROTATED.search(entry.name):
            add(_pm2_rotated(path))
        elif entry.name.endswith(".log"):
            match = _PM2_APP_LOG.match(entry.name)
            target = match.group("app") if match else "<app>"
            add(
                _finding(
                    "bt.pm2-log",
                    path,
                    label="pm2 process log",
                    kind="log",
                    action=Action.REPORT,
                    risk=RiskLevel.MEDIUM,
                    reason="The live log of a process run by pm2. pm2 keeps it open, so "
                    "moving it would not free the space. Empty it with "
                    f"`pm2 flush {target}`.",
                    regenerate="pm2 keeps writing to it while the process runs.",
                )
            )

    for entry in _pm2_entries(loc.pm2_home):
        path = os.path.normpath(entry.path)
        stem = entry.name.split("__", 1)[0].split(".log", 1)[0]
        if path not in seen and stem in _PM2_HOME_LOGS and _PM2_ROTATED.search(entry.name):
            add(_pm2_rotated(path))

    daemon = os.path.normpath(loc.pm2_daemon_log)
    if daemon not in seen and os.path.isfile(daemon) and not os.path.islink(daemon):
        add(
            _finding(
                "bt.pm2-log",
                daemon,
                label="pm2 daemon log",
                kind="log",
                action=Action.REPORT,
                risk=RiskLevel.MEDIUM,
                reason="pm2's own log, held open by the pm2 daemon. `pm2 flush` with no "
                "app name empties it along with every process log.",
                regenerate="The pm2 daemon keeps writing to it.",
            )
        )
    return findings


def _is_subtensor_checkout(directory: str) -> bool:
    for manifest in _SUBTENSOR_MANIFESTS:
        try:
            with open(os.path.join(directory, manifest), encoding="utf-8") as handle:
                if _SUBTENSOR_MARKER in handle.read(1_000_000):
                    return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def _subtensor_findings(root: str) -> list[Finding]:
    """Find ``target/`` under subtensor checkouts below ``root``.

    Only a ``target`` directory next to the checkout's ``Cargo.toml`` is
    considered. A shared ``CARGO_TARGET_DIR`` is never offered, because other
    Rust projects may build into it too.
    """
    root = os.path.abspath(root)
    findings: list[Finding] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        if "Cargo.toml" in filenames and "target" in dirnames:
            target = os.path.join(dirpath, "target")
            if not os.path.islink(target) and _is_subtensor_checkout(dirpath):
                findings.append(
                    _finding(
                        "bt.subtensor-target",
                        target,
                        label="subtensor build output",
                        kind="build",
                        action=Action.OPT_IN,
                        risk=RiskLevel.MEDIUM,
                        reason="Cargo build output of a subtensor checkout (node binary, "
                        "runtime wasm, incremental caches). Often tens of GB.",
                        regenerate="`cargo build --release` (a full rebuild takes a while).",
                        opt_in="builds",
                    )
                )
                dirnames[:] = []
                continue
        dirnames[:] = [
            d for d in dirnames if d not in _PRUNE_DIRS and not d.startswith(".bittensor")
        ]
    return findings


def discover(
    *,
    home: str | None = None,
    roots: Iterable[str] = (),
    env: Mapping[str, str] | None = None,
    tmp_root: str | None = None,
    node_pids: Callable[[], set[int] | None] | None = None,
) -> list[Finding]:
    """Return every Devklean BT finding for ``home`` and the project ``roots``.

    Findings are sorted: cleanable first, then opt-in, report, protected; by
    size (largest first) within each group. ``tmp_root`` and ``node_pids``
    replace ``/tmp`` and the process check in tests.
    """
    env = os.environ if env is None else env
    loc = resolve(home, env, tmp_root=tmp_root)
    wallet_paths = configured_wallet_paths(loc, env)

    findings = _home_findings(loc, wallet_paths)
    findings.extend(_hf_findings(loc))
    findings.extend(_node_base_findings(loc))
    findings.extend(_pm2_findings(loc))
    if any(_real_dir(base) for base in loc.localnet_dirs):
        check = node_pids or processes.running_node_pids
        findings.extend(_localnet_findings(loc, check()))
    seen_targets: set[str] = set()
    for root in roots:
        for finding in _subtensor_findings(root):
            if finding.path not in seen_targets:
                seen_targets.add(finding.path)
                findings.append(finding)

    order = {Action.CLEAN: 0, Action.OPT_IN: 1, Action.REPORT: 2, Action.PROTECTED: 3}
    findings.sort(key=lambda f: (order[f.action], -f.size, f.path))
    return findings


def select_for_clean(findings: Iterable[Finding], opt_in: Iterable[str] = ()) -> list[Finding]:
    """Pick the findings ``clean`` acts on: every CLEAN, plus OPT_IN in enabled groups."""
    enabled = set(opt_in)
    unknown = enabled - set(OPT_IN_GROUPS)
    if unknown:
        raise ValueError(f"unknown opt-in group(s): {', '.join(sorted(unknown))}")
    return [
        f
        for f in findings
        if f.action is Action.CLEAN or (f.action is Action.OPT_IN and f.opt_in in enabled)
    ]
