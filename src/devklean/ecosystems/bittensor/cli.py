"""``devklean-bt``: find and safely clean Bittensor clutter.

Usage::

    devklean-bt scan [--root PATH ...] [--no-docker] [--json]
    devklean-bt clean [--root PATH ...] [--include GROUP ...] [--dry-run] [--yes] [--json]
    devklean-bt doctor [--json]       # exit 0 ok, 1 warnings, 2 could not check everything
    devklean-bt rules [--json]

``scan`` only reads; it also asks the ``docker`` CLI for subtensor images and
volumes, which are reported and never removed. ``clean`` moves the selected
items to the OS trash through devklean's own deletion pipeline
(``devklean.deletion.delete_items``), behind ``BittensorSafetyValidator``;
they show up in ``devklean history``. Wallets and configuration are never
selected and the validator refuses them even if they were. ``doctor`` checks
wallet permissions and encryption and changes nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Callable, Sequence, TextIO

from devklean._version import __version__
from devklean.cli.confirmation import confirm_large_deletion, exceeds_threshold
from devklean.config.models import DEFAULT_CONFIRM_THRESHOLD
from devklean.deletion.trash import delete_items
from devklean.ecosystems.base import Action, Finding
from devklean.ecosystems.bittensor.detect import OPT_IN_GROUPS, discover, select_for_clean
from devklean.ecosystems.bittensor.docker import docker_findings
from devklean.ecosystems.bittensor.guard import BittensorSafetyValidator
from devklean.ecosystems.bittensor.locations import configured_wallet_paths, resolve
from devklean.ecosystems.bittensor.tool_versions import VALIDATED as VALIDATED_TOOL_VERSIONS
from devklean.ecosystems.bittensor.tool_versions import differs as tool_version_differs
from devklean.ecosystems.bittensor.tool_versions import installed as installed_tool_versions
from devklean.ecosystems.bittensor.wallet_check import INCOMPLETE, WARNING, Issue
from devklean.ecosystems.bittensor.wallet_check import check as check_wallets
from devklean.formatting import format_size
from devklean.output.console import Console

JSON_SCHEMA = "devklean-bt/1"
DOCTOR_SCHEMA = "devklean-bt-doctor/1"

# A rule with more items than this in one section shows only its largest few
# in the text report (``--json`` always lists every item).
_COLLAPSE_AFTER = 5
_COLLAPSE_SHOW = 3

_SECTIONS = (
    (Action.CLEAN, "Safe to clean"),
    (Action.OPT_IN, "Opt-in (cleaned only with --include GROUP)"),
    (Action.REPORT, "Report only (never cleaned)"),
    (Action.PROTECTED, "Protected (never touched)"),
)

RULES: tuple[tuple[str, str, str, str], ...] = (
    ("bt.runtime-cache", "clean", "low", "~/.bittensor/runtime-cache (SDK 11 metadata cache)"),
    ("bt.substrate-cache", "clean", "low", "~/.cache/async-substrate-interface (cache file)"),
    ("bt.debug-log", "clean", "low", "~/.bittensor/debug.txt (btcli v9 debug log)"),
    ("bt.debug-export", "opt_in:exports", "low", "~/.bittensor/debug-export"),
    ("bt.dashboards", "opt_in:exports", "low", "~/.bittensor/dashboard (saved dashboards)"),
    ("bt.hf-model", "opt_in:model-caches", "medium", "Hugging Face hub cache, per model"),
    ("bt.subtensor-target", "opt_in:builds", "medium", "target/ of a subtensor checkout"),
    (
        "bt.localnet-state",
        "opt_in:localnet",
        "medium",
        "/tmp/{one,two,three}/chains/bittensor/db (localnet.sh; not while a node runs)",
    ),
    (
        "bt.pm2-rotated-log",
        "opt_in:pm2-logs",
        "low",
        "~/.pm2/logs and ~/.pm2: pm2-logrotate and logrotate archives",
    ),
    ("bt.node-chain-data", "report", "high", "node-subtensor default --base-path"),
    ("bt.docker-image", "report", "medium", "subtensor Docker images (scan only, via docker CLI)"),
    ("bt.docker-volume", "report", "high", "subtensor Docker volumes (scan only, via docker CLI)"),
    ("bt.neuron-data", "report", "high", "~/.bittensor/miners (logs and validator state)"),
    ("bt.pm2-log", "report", "medium", "live pm2 logs in ~/.pm2/logs and ~/.pm2/pm2.log"),
    ("bt.unrecognized", "report", "high", "anything else in ~/.bittensor"),
    ("bt.wallets", "protected", "high", "~/.bittensor/wallets and any configured wallet_path"),
    ("bt.user-data", "protected", "high", "config, address book, proxies, bridge token"),
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devklean-bt",
        description="Find and safely clean Bittensor clutter. Wallets are never touched.",
    )
    parser.add_argument("--version", action="version", version=f"devklean-bt {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--root",
            action="append",
            default=[],
            metavar="PATH",
            help="Also look for subtensor checkouts under PATH (repeatable).",
        )
        p.add_argument("--json", action="store_true", help="Print JSON instead of text.")

    scan = sub.add_parser("scan", help="Show what Devklean BT finds. Read-only.")
    common(scan)
    scan.add_argument(
        "--no-docker",
        action="store_true",
        help="Do not ask Docker for subtensor images and volumes.",
    )

    clean = sub.add_parser("clean", help="Move selected items to the OS trash.")
    common(clean)
    clean.add_argument(
        "--include",
        action="append",
        default=[],
        choices=OPT_IN_GROUPS,
        metavar="GROUP",
        help=f"Also clean an opt-in group: {', '.join(OPT_IN_GROUPS)} (repeatable).",
    )
    clean.add_argument("--dry-run", action="store_true", help="Show the plan; change nothing.")
    clean.add_argument("-y", "--yes", action="store_true", help="Skip the y/N prompt.")

    doctor = sub.add_parser(
        "doctor",
        help="Check wallets for unsafe permissions or an unencrypted coldkey. Read-only.",
    )
    doctor.add_argument("--json", action="store_true", help="Print JSON instead of text.")

    rules = sub.add_parser("rules", help="Print the rule table.")
    rules.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    return parser


def _short(path: str, home: str) -> str:
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home) :].replace(os.sep, "/")
    return path


def _render_findings(findings: Sequence[Finding], home: str, console: Console) -> None:
    console.plain(console.paint("Devklean BT", "bold") + " - Bittensor clutter")
    if not findings:
        console.plain("")
        console.info("Nothing found. No ~/.bittensor, caches or subtensor builds here.")
        return
    for action, title in _SECTIONS:
        group = [f for f in findings if f.action is action]
        if not group:
            continue
        total = sum(f.size for f in group)
        console.plain("")
        heading = f"{title}: {len(group)} item(s)"
        if action is not Action.PROTECTED:
            heading += f", {format_size(total)}"
        console.plain(console.paint(heading, "bold"))
        by_rule: dict[str, list[Finding]] = {}
        for f in group:
            by_rule.setdefault(f.rule_id, []).append(f)
        shown: dict[str, int] = {}
        for f in group:
            members = by_rule[f.rule_id]
            shown[f.rule_id] = shown.get(f.rule_id, 0) + 1
            if len(members) > _COLLAPSE_AFTER and shown[f.rule_id] > _COLLAPSE_SHOW:
                if shown[f.rule_id] == _COLLAPSE_SHOW + 1:
                    rest = members[_COLLAPSE_SHOW:]
                    total_rest = (
                        ""
                        if action is Action.PROTECTED
                        else (f"{format_size(sum(g.size for g in rest)):>10}  ")
                    )
                    console.plain(f"  {total_rest}... and {len(rest)} more ({f.label})")
                continue
            size = "" if action is Action.PROTECTED else f"{format_size(f.size):>10}  "
            tag = f" [--include {f.opt_in}]" if f.opt_in else ""
            console.plain(f"  {size}{_short(f.path, home)}")
            console.detail(f"      {f.label}{tag}. {f.reason}")
    cleanable = [f for f in findings if f.action is Action.CLEAN]
    console.plain("")
    if cleanable:
        console.info(
            f"`devklean-bt clean` moves {len(cleanable)} item(s) "
            f"(~{format_size(sum(f.size for f in cleanable))}) to the trash."
        )


def _scan_payload(
    findings: Sequence[Finding], home: str, docker: dict[str, object]
) -> dict[str, object]:
    totals = {
        action.value: sum(f.size for f in findings if f.action is action)
        for action in (Action.CLEAN, Action.OPT_IN, Action.REPORT)
    }
    return {
        "schema": JSON_SCHEMA,
        "version": __version__,
        "home": home,
        "totals": totals,
        "docker": docker,
        "findings": [f.to_dict() for f in findings],
    }


_ACTION_ORDER = {Action.CLEAN: 0, Action.OPT_IN: 1, Action.REPORT: 2, Action.PROTECTED: 3}


def collect(
    home: str, roots: Sequence[str] = (), *, docker: bool = True
) -> tuple[list[Finding], dict[str, object]]:
    """Run the scan: filesystem findings plus, if ``docker``, the Docker report.

    Returns the sorted findings and the ``docker`` object of the JSON payload.
    Read-only; shared by ``devklean-bt scan`` and the MCP ``bittensor_scan`` tool.
    """
    findings = discover(home=home, roots=roots)
    if not docker:
        return findings, {"checked": False, "note": "skipped with --no-docker"}
    extra, note = docker_findings()
    merged = sorted([*findings, *extra], key=lambda f: (_ACTION_ORDER[f.action], -f.size, f.path))
    return merged, {"checked": not note, "note": note}


def scan_report(
    home: str | None = None, roots: Sequence[str] = (), *, docker: bool = True
) -> dict[str, object]:
    """The ``devklean-bt scan --json`` payload (schema ``devklean-bt/1``)."""
    home = os.path.abspath(home or os.path.expanduser("~"))
    findings, docker_info = collect(home, roots, docker=docker)
    return _scan_payload(findings, home, docker_info)


def _run_scan(args: argparse.Namespace, home: str, out: TextIO) -> int:
    findings, docker = collect(home, args.root, docker=not args.no_docker)
    if args.json:
        out.write(json.dumps(_scan_payload(findings, home, docker), indent=2) + "\n")
    else:
        console = Console(stream=out)
        _render_findings(findings, home, console)
        note = str(docker["note"])
        if note and not args.no_docker and note != "Docker is not installed":
            console.detail(f"Docker images and volumes were not checked: {note}.")
    return 0


def _run_clean(
    args: argparse.Namespace,
    home: str,
    out: TextIO,
    err: TextIO,
    input_fn: Callable[[str], str],
) -> int:
    findings = discover(home=home, roots=args.root)
    selected = select_for_clean(findings, args.include)
    console = Console(stream=err if args.json else out)

    if not selected:
        if args.json:
            out.write(json.dumps(_clean_payload([], [], [], 0, dry_run=args.dry_run)) + "\n")
        else:
            console.info("Nothing to clean.")
            skipped = [f for f in findings if f.action is Action.OPT_IN]
            if skipped:
                groups = sorted({f.opt_in for f in skipped})
                console.detail(f"Opt-in items were skipped; add --include {' / '.join(groups)}.")
        return 0

    total = sum(f.size for f in selected)
    if not args.json:
        console.plain(console.paint("Devklean BT clean plan", "bold"))
        for f in selected:
            console.plain(f"  {format_size(f.size):>10}  {_short(f.path, home)}  ({f.label})")
        console.plain(f"  Total: ~{format_size(total)}")

    if not args.dry_run:
        if not args.yes and not args.json:
            answer = input_fn(f"Move {len(selected)} item(s) to the trash? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                console.info("Cancelled. Nothing was changed.")
                return 1
        elif not args.yes and args.json:
            console.error("--json with clean needs --yes or --dry-run (no prompt in JSON mode).")
            return 2
        threshold = DEFAULT_CONFIRM_THRESHOLD
        if exceeds_threshold(total, threshold) and not confirm_large_deletion(
            len(selected), total, threshold, input_fn=input_fn, stream=err
        ):
            console.info("Cancelled. Nothing was changed.")
            return 1

    loc = resolve(home)
    validator = BittensorSafetyValidator(loc, configured_wallet_paths(loc))
    result = delete_items(
        [f.to_cleanable() for f in selected], total, validator=validator, dry_run=args.dry_run
    )

    if args.json:
        payload = _clean_payload(
            list(result.deleted),
            [{"path": x.path, "error": x.error} for x in result.failed],
            [{"path": p.path, "error": p.error} for p in result.partial],
            result.total_size,
            dry_run=args.dry_run,
        )
        out.write(json.dumps(payload, indent=2) + "\n")
    else:
        verb = "Would move" if args.dry_run else "Moved"
        if result.deleted:
            console.success(
                f"{verb} {len(result.deleted)} item(s) (~{format_size(result.total_size)}) "
                "to the trash."
            )
        for failure in result.failed:
            console.error(failure.error)
        if result.deleted and not args.dry_run:
            console.detail("Recover from your system trash; `devklean history` lists them.")
    return 1 if result.failed else 0


def _clean_payload(
    deleted: list[str],
    failed: list[dict[str, str]],
    partial: list[dict[str, str]],
    size: int,
    *,
    dry_run: bool,
) -> dict[str, object]:
    return {
        "schema": JSON_SCHEMA,
        "version": __version__,
        "dry_run": dry_run,
        "moved_to_trash": deleted,
        "failed": failed,
        "partial": partial,
        "size": size,
    }


def _doctor_status(issues: Sequence[Issue]) -> str:
    if any(i.level == WARNING for i in issues):
        return "warnings"
    if any(i.level == INCOMPLETE for i in issues):
        return "incomplete"
    return "ok"


# Exit status of ``devklean-bt doctor`` for each result.
DOCTOR_EXIT = {"ok": 0, "warnings": 1, "incomplete": 2}


def doctor_report(
    home: str | None = None,
    *,
    which: Callable[[str], str | None] | None = None,
) -> dict[str, object]:
    """The ``devklean-bt doctor --json`` payload (schema ``devklean-bt-doctor/1``).

    ``status`` is ``ok`` (nothing found and everything checked), ``warnings``
    (at least one problem) or ``incomplete`` (no problem found, but part of a
    wallet could not be checked). ``tools`` lists the installed version of
    each tool next to the version Devklean BT's rules were checked against.
    """
    home = os.path.abspath(home or os.path.expanduser("~"))
    issues = check_wallets(home)
    found = installed_tool_versions() if which is None else installed_tool_versions(which)
    return {
        "schema": DOCTOR_SCHEMA,
        "version": __version__,
        "home": home,
        "status": _doctor_status(issues),
        "warnings": sum(1 for i in issues if i.level == WARNING),
        "incomplete": sum(1 for i in issues if i.level == INCOMPLETE),
        "issues": [i.to_dict() for i in issues],
        "tools": {
            name: {"installed": found[name], "checked_against": checked}
            for name, checked in VALIDATED_TOOL_VERSIONS.items()
        },
    }


_DOCTOR_MARKERS = {WARNING: "!", INCOMPLETE: "?"}


def _render_doctor(payload: dict[str, object], home: str, console: Console) -> None:
    console.plain(console.paint("Devklean BT doctor", "bold") + " - wallet safety")
    issues = payload["issues"]
    assert isinstance(issues, list)
    for issue in issues:
        console.plain("")
        marker = _DOCTOR_MARKERS.get(issue["level"], "-")
        console.plain(f"{marker} {issue['message']}")
        console.detail(f"    {_short(issue['path'], home)}")
        if issue["fix"]:
            console.detail(f"    Fix: {issue['fix']}")

    tools = payload["tools"]
    assert isinstance(tools, dict)
    console.plain("")
    console.plain(console.paint("Tool versions", "bold") + " (installed / rules checked against)")
    for name, row in tools.items():
        found = row["installed"]
        note = ""
        if found is None:
            found = "not found"
        elif tool_version_differs(name, found):
            note = "  (newer or older release: locations may have changed)"
        console.plain(f"  {name:<26} {found:<12} {row['checked_against']}{note}")

    console.plain("")
    status = payload["status"]
    if status == "warnings":
        console.info(f"{payload['warnings']} warning(s). devklean changed nothing.")
        if payload["incomplete"]:
            console.info(f"{payload['incomplete']} item(s) could not be fully checked.")
    elif status == "incomplete":
        console.info(
            f"No problems found, but {payload['incomplete']} item(s) could not be fully "
            "checked, so this is not a clean result."
        )
    else:
        console.info("No wallet problems found.")


def _run_doctor(args: argparse.Namespace, home: str, out: TextIO) -> int:
    payload = doctor_report(home)
    if args.json:
        out.write(json.dumps(payload, indent=2) + "\n")
    else:
        _render_doctor(payload, home, Console(stream=out))
    return DOCTOR_EXIT[str(payload["status"])]


def _run_rules(args: argparse.Namespace, out: TextIO) -> int:
    if args.json:
        rows = [{"rule_id": r, "action": a, "risk": k, "location": loc} for r, a, k, loc in RULES]
        out.write(json.dumps({"schema": JSON_SCHEMA, "rules": rows}, indent=2) + "\n")
        return 0
    console = Console(stream=out)
    for rule_id, action, risk, location in RULES:
        console.plain(f"{rule_id:<22} {action:<20} {risk:<7} {location}")
    return 0


def run(
    argv: Sequence[str] | None = None,
    *,
    home: str | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    input_fn: Callable[[str], str] | None = None,
) -> int:
    """Entry point with injectable I/O, used by ``main`` and the tests."""
    args = build_parser().parse_args(argv)
    home = os.path.abspath(home or os.path.expanduser("~"))
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    ask = input_fn if input_fn is not None else input
    if args.command == "scan":
        return _run_scan(args, home, out)
    if args.command == "doctor":
        return _run_doctor(args, home, out)
    if args.command == "clean":
        return _run_clean(args, home, out, err, ask)
    return _run_rules(args, out)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(run())
    except KeyboardInterrupt:
        sys.exit(130)
